"""Bounded, deterministic Xiangqi search using the same legal rules as the server.

Iterative-deepening negamax, alpha-beta, capture quiescence and best-move
ordering. Only fully completed root iterations replace the last good move.
"""
from __future__ import annotations

from dataclasses import dataclass
from time import monotonic

from . import xiangqi as x

# Depth is in half-moves. Time budgets are deliberately bounded for shared rooms.
LIMITS = {"easy": (2, .18), "normal": (4, 1.25), "hard": (6, 3.5)}
MATE = 100_000
INF = 1_000_000
VALUE = {"K": 0, "R": 900, "C": 450, "N": 420, "A": 210, "B": 210, "P": 100}
QDEPTH = 5


class SearchTimeout(Exception):
    pass


@dataclass(frozen=True)
class SearchResult:
    move: tuple[int, int, int, int] | None
    score: int
    depth: int
    nodes: int
    elapsed: float


def piece_score(piece, r, c):
    color, kind = piece
    advance = 9-r if color=="r" else r
    center = 4-abs(c-4)
    if kind == "K":
        return 8 if advance==0 else 0
    if kind == "P":
        return VALUE[kind]+5*advance+(55+7*center if advance>=5 else 0)
    if kind == "N":
        return VALUE[kind]+10*center+6*min(advance,6)-(24 if advance==0 else 0)
    if kind == "C":
        return VALUE[kind]+5*center+3*min(advance,6)
    if kind == "R":
        return VALUE[kind]+5*center+5*min(advance,6)-(16 if advance==0 else 0)
    return VALUE[kind]+(5 if kind=="A" and c==4 else 0)


PIECE_TABLE = {color+kind: tuple(tuple(piece_score(color+kind,r,c)*(1 if color=="r" else -1)
                                    for c in range(9)) for r in range(10))
               for color in "rb" for kind in VALUE}


def evaluate(board, side):
    score = sum(PIECE_TABLE[p][r][c] for r,row in enumerate(board)
                for c,p in enumerate(row) if p)
    return score if side=="red" else -score


class Engine:
    def __init__(self, game, seconds):
        self.board = [row[:] for row in game["board"]]
        self.counts = dict(game.get("positions",{}))
        self.quiet = game.get("quietMoves",0)
        self.red_score = evaluate(self.board,"red")
        self.start = monotonic()
        self.deadline = self.start+seconds
        self.nodes = 0
        # Cache best moves, not scores: repetition depends on the actual path.
        self.hints = {}
        self.killers = {}
        self.history = {}

    def visit(self):
        self.nodes += 1
        if monotonic() >= self.deadline:
            raise SearchTimeout

    def ordered(self, moves, key, ply):
        board = self.board
        hint = self.hints.get(key)
        killer = self.killers.get(ply)
        def rank(m):
            r,c,tr,tc = m
            p,target = board[r][c],board[tr][tc]
            if m==hint:
                return 10_000_000
            if target:
                return 100_000+16*VALUE[target[1]]-VALUE[p[1]]
            return (20_000 if m==killer else 0)+self.history.get((p[0],m),0)+(PIECE_TABLE[p][tr][tc]-PIECE_TABLE[p][r][c])*(1 if p[0]=="r" else -1)
        return sorted(moves, key=rank, reverse=True)

    def make(self, move, side, quiet):
        r,c,tr,tc = move
        p,cap = self.board[r][c],self.board[tr][tc]
        self.red_score += PIECE_TABLE[p][tr][tc]-PIECE_TABLE[p][r][c]-(PIECE_TABLE[cap][tr][tc] if cap else 0)
        self.board[r][c],self.board[tr][tc] = None,p
        key = x.position_key(self.board,x.enemy(side))
        self.counts[key] = self.counts.get(key,0)+1
        return p,cap,key,0 if cap or p[1]=="P" else quiet+1

    def unmake(self, move, p, cap, key):
        r,c,tr,tc = move
        self.red_score -= PIECE_TABLE[p][tr][tc]-PIECE_TABLE[p][r][c]-(PIECE_TABLE[cap][tr][tc] if cap else 0)
        self.board[r][c],self.board[tr][tc] = p,cap
        self.counts[key]-=1
        if not self.counts[key]:
            del self.counts[key]

    def child(self, move, side, quiet, depth, alpha, beta, ply, qleft):
        p,cap,key,next_quiet = self.make(move,side,quiet)
        try:
            return -self.node(x.enemy(side),depth,-beta,-alpha,ply+1,next_quiet,key,qleft)
        finally:
            self.unmake(move,p,cap,key)

    def node(self, side, depth, alpha, beta, ply, quiet, key, qleft):
        self.visit()
        board = self.board
        checked = x.in_check(board,side)
        # At normal search nodes and while in check consider every legal reply.
        # At a quiet leaf extend forcing captures only, but detect stalemate.
        full = depth>0 or checked
        if full:
            moves = list(x.legal_moves(board,side))
            if not moves:
                return -MATE+ply
        else:
            moves = list(x.legal_moves(board,side,captures_only=True))
            if not moves and next(x.legal_moves(board,side),None) is None:
                return -MATE+ply
        if self.counts.get(key,0)>=3 or quiet>=120:
            return 0
        stand = self.red_score if side=="red" else -self.red_score
        if depth<=0:
            if qleft<=0:
                return stand-(35 if checked else 0)
            if not checked:
                if stand>=beta:
                    return stand
                alpha=max(alpha,stand)
                best=stand
            else:
                best=-INF
        else:
            best=-INF
        best_move=None
        for move in self.ordered(moves,key,ply):
            score=self.child(move,side,quiet,depth-1,alpha,beta,ply,qleft if depth>0 else qleft-1)
            if score>best:
                best,best_move=score,move
            alpha=max(alpha,score)
            if alpha>=beta:
                if depth>0 and not board[move[2]][move[3]]:
                    self.killers[ply]=move
                    p=board[move[0]][move[1]]
                    hist=(p[0],move)
                    self.history[hist]=min(10_000,self.history.get(hist,0)+depth*depth)
                break
        if best_move is not None and depth>0:
            self.hints[key]=best_move
        return best

    def root(self, side, depth, moves, key):
        best,best_move=-INF,None
        for move in self.ordered(moves,key,0):
            self.visit()
            score=self.child(move,side,self.quiet,depth-1,best,INF,0,QDEPTH)
            if score>best:
                best,best_move=score,move
        self.hints[key]=best_move
        return best_move,best


def search(game, *, max_depth=None, seconds=None):
    level=game.get("aiLevel",x.DEFAULT_AI_LEVEL)
    configured_depth,configured_seconds=LIMITS[level]
    engine=Engine(game,configured_seconds if seconds is None else seconds)
    side=game["currentSide"]
    key=x.position_key(engine.board,side)
    engine.counts.setdefault(key,1)
    moves=list(x.legal_moves(engine.board,side))
    if not moves:
        return SearchResult(None,-MATE,0,0,monotonic()-engine.start)
    # Always return a legal fallback, even on a slow host that hits the budget
    # before the first depth completes.
    best=engine.ordered(moves,key,0)[0]
    score=evaluate(engine.board,side)
    completed=0
    for depth in range(1,(configured_depth if max_depth is None else max_depth)+1):
        try:
            move,value=engine.root(side,depth,moves,key)
        except SearchTimeout:
            break
        best,score,completed=move,value,depth
        if abs(score)>=MATE-100:
            break
    return SearchResult(best,score,completed,engine.nodes,monotonic()-engine.start)
