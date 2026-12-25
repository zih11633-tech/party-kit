"""Time-bounded Xiangqi search, with a compact board and three selectable strength levels.

Negamax/PVS, alpha-beta, iterative deepening, capture quiescence, hash move
ordering, repetition-aware transposition bounds, and verified late-move
reductions. A canceled or incomplete iteration never overwrites a completed
root result, except when a fully searched alternative in a partial iteration
outscores the previous best in the deeper search. The service
validates the chosen move using its own rules.
"""
from __future__ import annotations

from dataclasses import dataclass
from time import monotonic

from . import xiangqi as x
from .xiangqi_search_position import (
    Position, RED, P, VALUE, MG, decode,
)

# Depth in half-moves, seconds per search (plus the existing presentation delay).
LIMITS = {"normal": (5, 2.0), "hard": (8, 5.0), "inferno": (12, 10.0)}
MATE = 100_000
INF = 1_000_000
QDEPTH = 7
EXACT, LOWER, UPPER = 0, 1, 2
TT_MAX = 100_000


class SearchTimeout(Exception):
    pass


@dataclass(frozen=True)
class SearchResult:
    move: tuple[int, int, int, int] | None
    score: int
    depth: int
    nodes: int
    elapsed: float
    partial_depth: int | None = None


@dataclass(slots=True)
class Entry:
    depth: int
    score: int
    flag: int
    move: int | None
    quiet: int
    signature: int


def store_score(score, ply):
    if score>MATE-1000:
        return score+ply
    if score<-MATE+1000:
        return score-ply
    return score


def load_score(score, ply):
    if score>MATE-1000:
        return score-ply
    if score<-MATE+1000:
        return score+ply
    return score


def evaluate(board, side):
    return Position({"board":board,"currentSide":side}).evaluate(RED if side=="red" else 8)


class Engine:
    def __init__(self, game, seconds):
        self.pos=Position(game)
        self.start=monotonic()
        self.deadline=self.start+max(0,seconds)
        self.cancel=game.get("_cancelSearch")
        self.nodes=0
        self.tt={}
        self.killers={}
        self.history={}
        self.evals={}
        self.root_scores={}
        self.partial=None

    def visit(self):
        self.nodes+=1
        if monotonic()>=self.deadline or (self.cancel is not None and self.cancel.is_set()):
            raise SearchTimeout

    def static(self, side):
        # Hash includes side to move, so static value is safe across histories.
        key=self.pos.key
        value=self.evals.get(key)
        if value is None:
            value=self.pos.evaluate(side)
            if len(self.evals)<TT_MAX:
                self.evals[key]=value
        return value

    def ordered(self, moves, side, ply, hint=None):
        b=self.pos.b
        killers=self.killers.get(ply,())
        hist=self.history
        sign=1 if side==RED else -1
        def rank(m):
            if m==hint:
                return 10_000_000
            s,t=m>>7,m&127
            p,cap=b[s],b[t]
            if cap:
                return 100_000+16*VALUE[cap&7]-VALUE[p&7]
            return (22_000 if killers and m==killers[0] else 19_000 if m in killers else 0)+hist.get((side,m),0)+(MG[p][t]-MG[p][s])*sign
        return sorted(moves,key=rank,reverse=True)

    def remember(self, key, depth, score, flag, move, quiet, ply):
        old=self.tt.get(key)
        if old and old.depth>depth and old.signature==self.pos.signature and old.quiet==quiet:
            return
        if old is None and len(self.tt)>=TT_MAX:
            return
        self.tt[key]=Entry(depth,store_score(score,ply),flag,move,quiet,self.pos.signature)

    def terminal_draw(self, side, quiet, ply):
        if self.pos.counts.get(self.pos.key,0)>=3 or quiet>=120:
            return 0 if self.pos.has_legal(side) else -MATE+ply
        return None

    def qsearch(self, side, alpha, beta, ply, quiet, left):
        self.visit()
        pos=self.pos
        terminal=self.terminal_draw(side,quiet,ply)
        if terminal is not None:
            return terminal
        checked=pos.checked(side)
        stand=self.static(side)
        if left<=0:
            return stand-(42 if checked else 0) if pos.has_legal(side) else -MATE+ply
        if not checked:
            # Even on a beta cutoff, a stalemated player loses in Xiangqi.
            if stand>=beta:
                return stand if pos.has_legal(side) else -MATE+ply
            alpha=max(alpha,stand)
            best=stand
        else:
            best=-INF
        found=False
        for move in self.ordered(pos.pseudo(side,captures=not checked),side,ply):
            undo=pos.push(move,side,quiet)
            if undo is None:
                continue
            found=True
            try:
                # In a non-check capture sequence, a clearly insufficient
                # material gain need not be extended. Checks and evasions
                # always bypass this conservative delta filter.
                if (not checked and undo[1] and abs(alpha)<MATE-1000
                        and stand+VALUE[undo[1]&7]+210<alpha
                        and not pos.checked(side^8)):
                    continue
                score=-self.qsearch(side^8,-beta,-alpha,ply+1,undo[-1],left-1)
            finally:
                pos.pop(move,undo)
            best=max(best,score)
            alpha=max(alpha,score)
            if alpha>=beta:
                return best
        if not found and (checked or not pos.has_legal(side)):
            return -MATE+ply
        return best

    def node(self, side, depth, alpha, beta, ply, quiet):
        if depth<=0:
            return self.qsearch(side,alpha,beta,ply,quiet,QDEPTH)
        self.visit()
        pos=self.pos
        terminal=self.terminal_draw(side,quiet,ply)
        if terminal is not None:
            return terminal
        key=pos.key
        entry=self.tt.get(key)
        if entry and entry.depth>=depth and entry.quiet==quiet and entry.signature==pos.signature:
            val=load_score(entry.score,ply)
            if entry.flag==EXACT or (entry.flag==LOWER and val>=beta) or (entry.flag==UPPER and val<=alpha):
                return val
        original_alpha=alpha
        checked=pos.checked(side)
        best,best_move=-INF,None
        seen=0
        for move in self.ordered(pos.pseudo(side),side,ply,entry.move if entry else None):
            undo=pos.push(move,side,quiet)
            if undo is None:
                continue
            try:
                if seen==0:
                    score=-self.node(side^8,depth-1,-beta,-alpha,ply+1,undo[-1])
                else:
                    # On late, non-forcing quiet moves, prove a shallow
                    # fail-low first. Every promising move is re-searched
                    # at full depth; never reduce an evasion or a check.
                    reduce=0
                    if (depth>=3 and seen>=5 and not checked and not undo[1]
                            and undo[0]&7!=P and move not in self.killers.get(ply,())
                            and not pos.checked(side^8) and abs(alpha)<MATE-1000):
                        reduce=1+(depth>=6 and seen>=12)
                    score=-self.node(side^8,depth-1-reduce,-alpha-1,-alpha,ply+1,undo[-1])
                    if reduce and score>alpha:
                        score=-self.node(side^8,depth-1,-alpha-1,-alpha,ply+1,undo[-1])
                    if alpha<score<beta:
                        score=-self.node(side^8,depth-1,-beta,-alpha,ply+1,undo[-1])
            finally:
                pos.pop(move,undo)
            seen+=1
            if score>best:
                best,best_move=score,move
            alpha=max(alpha,score)
            if alpha>=beta:
                if not undo[1]:
                    old=self.killers.get(ply,())
                    self.killers[ply]=(move,)+tuple(m for m in old if m!=move)[:1]
                    h=(side,move)
                    self.history[h]=min(16_000,self.history.get(h,0)+depth*depth)
                break
        if not seen:
            return -MATE+ply
        flag=LOWER if best>=beta else UPPER if best<=original_alpha else EXACT
        self.remember(key,depth,best,flag,best_move,quiet,ply)
        return best

    def root(self, side, depth, moves, hint):
        pos=self.pos
        self.partial=None
        current_scores={}
        best,best_move=-INF,None
        ordered=self.ordered(moves,side,0,hint)
        if self.root_scores:
            # First search the former principal move; then the most promising
            # tested alternatives from the preceding iteration.
            ordered.sort(key=lambda m:(m==hint,self.root_scores.get(m,-INF)),reverse=True)
        checked=pos.checked(side)
        for i,move in enumerate(ordered):
            self.visit()
            undo=pos.push(move,side,pos.quiet)
            if undo is None:
                continue
            try:
                if best_move is None:
                    score=-self.node(side^8,depth-1,-INF,INF,1,undo[-1])
                else:
                    # Late, quiet root candidates also get an inexpensive
                    # screening search, but any contender is checked at
                    # the full depth before it may replace the principal move.
                    reduced=(depth>=5 and i>=9 and not checked and not undo[1]
                             and undo[0]&7!=P and not pos.checked(side^8)
                             and abs(best)<MATE-1000)
                    score=-self.node(side^8,depth-1-int(reduced),-best-1,-best,1,undo[-1])
                    if reduced and score>best:
                        score=-self.node(side^8,depth-1,-best-1,-best,1,undo[-1])
                    if score>best:
                        score=-self.node(side^8,depth-1,-INF,-best,1,undo[-1])
            finally:
                pos.pop(move,undo)
            current_scores[move]=score
            if score>best:
                best,best_move=score,move
            self.partial=(best_move,best)
        self.root_scores=current_scores
        return best_move,best


def search(game, *, max_depth=None, seconds=None):
    level=game.get("aiLevel",x.DEFAULT_AI_LEVEL)
    if level=="easy":
        level=x.DEFAULT_AI_LEVEL
    configured_depth,configured_seconds=LIMITS[level]
    engine=Engine(game,configured_seconds if seconds is None else seconds)
    pos=engine.pos
    side=pos.side
    moves=pos.legal_moves(side)
    if not moves:
        return SearchResult(None,-MATE,0,0,monotonic()-engine.start)
    # Legal fallback for a zero budget or cancellation before depth one.
    best=engine.ordered(moves,side,0)[0]
    score=pos.evaluate(side)
    completed=0
    partial_depth=None
    limit=configured_depth if max_depth is None else max_depth
    for depth in range(1,limit+1):
        try:
            move,value=engine.root(side,depth,moves,best)
        except SearchTimeout:
            # The old best was searched first. If a different candidate
            # actually beat it at this depth, we can use that deeper result
            # while reporting only the last fully completed iteration.
            if completed and engine.partial and engine.partial[0]!=best:
                best,score=engine.partial
                partial_depth=depth
            break
        best,score,completed=move,value,depth
        if abs(score)>=MATE-100:
            break
    return SearchResult(decode(best),score,completed,engine.nodes,monotonic()-engine.start,partial_depth)
