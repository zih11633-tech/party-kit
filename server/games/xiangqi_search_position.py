"""Compact internal search board. The room's Xiangqi rules remain authoritative.

Every square is 0..89; pieces are 0 or (color bit | kind). Geometry tables
avoid rechecking coordinate bounds and movement patterns at each search node.
"""
from __future__ import annotations

import random

from . import xiangqi as rules

K, A, B, N, R, C, P = range(1, 8)
RED, BLACK = 0, 8
KINDS = " KABNRCP"
CODE = {color+kind: side|i for color,side in (("r",RED),("b",BLACK))
        for i,kind in enumerate(KINDS) if i}
CODE[None] = 0
CODE["."] = 0
BITS = tuple(1<<s for s in range(90))
ROWS = tuple(s//9 for s in range(90))
COLS = tuple(s%9 for s in range(90))
rng = random.Random(930417)
Z = tuple(tuple(rng.getrandbits(64) if p else 0 for _ in range(90)) for p in range(16))
FLIP = rng.getrandbits(64)
MASK = (1<<64)-1
CROSSED = ((1<<45)-1, ((1<<90)-1)^((1<<45)-1))
RIGHT_EDGE = sum(1<<(r*9+8) for r in range(10))

# Centipawn-like units, tapered opening/endgame tables. Keep a healthy
# distinction between rook, cannon, horse, defensive pieces and crossed pawns.
VALUE = (0,0,205,205,425,900,450,100)
END_VALUE = (0,0,190,195,455,940,420,115)
PHASE = (0,0,0,0,2,4,2,0)
MAX_PHASE = 32


def piece_scores(piece, sq):
    color,kind = piece&8,piece&7
    advance = 9-ROWS[sq] if color==RED else ROWS[sq]
    col=COLS[sq]
    center=4-abs(col-4)
    mg,eg=VALUE[kind],END_VALUE[kind]
    if kind==K:
        return (12-20*advance-9*abs(col-4), -4*advance-6*abs(col-4))
    if kind==A:
        return mg+(12 if col==4 else 0), eg+(7 if col==4 else 0)
    if kind==B:
        return mg+(9 if col==4 else 0), eg+(5 if col==4 else 0)
    if kind==P:
        crossed=advance>=5
        # Endgame pawns are strongest after crossing; the final rank loses
        # forward mobility, so do not blindly rush a pawn to the edge.
        return (mg+5*advance+center*3+(40+10*center if crossed else 0)-(12 if advance==9 else 0),
                eg+7*advance+center*5+(72+13*center if crossed else 0)-(30 if advance==9 else 0))
    if kind==N:
        return (mg+center*14+12*min(advance,5)-32*(advance==0)-15*(col in (0,8)),
                eg+center*15+10*min(advance,7)-22*(col in (0,8)))
    if kind==R:
        return (mg+7*center+10*min(advance,7)-25*(advance==0),
                eg+7*center+11*min(advance,8)-18*(advance==0))
    # Central and active cannons are valuable early; in sparse endings
    # horses get a little more weight than cannons, which need a screen.
    return (mg+7*center+16*(col==4)+6*min(advance,6)-12*(advance==0),
            eg+6*center+5*min(advance,6))


TABLE = tuple(tuple(piece_scores(p,s) if p&7 else (0,0) for s in range(90)) for p in range(16))
MG = tuple(tuple(t[0]*(1 if p<8 else -1) for t in row) for p,row in enumerate(TABLE))
EG = tuple(tuple(t[1]*(1 if p<8 else -1) for t in row) for p,row in enumerate(TABLE))


def square(r,c):
    return r*9+c if 0<=r<10 and 0<=c<9 else -1


RAYS=[]
for s in range(90):
    r,c=divmod(s,9)
    rays=[]
    for dr,dc in rules.STRAIGHT:
        ray=[]
        rr,cc=r+dr,c+dc
        while 0<=rr<10 and 0<=cc<9:
            ray.append(rr*9+cc)
            rr,cc=rr+dr,cc+dc
        rays.append(tuple(ray))
    RAYS.append(tuple(rays))
RAYS=tuple(RAYS)

# Non-sliding moves and inverse attack patterns. A blocker of -1 means no
# horse leg/elephant eye. Palace and river restrictions are baked into tables.
STEPS=[[()] * 90 for _ in range(16)]
ATTACKS=[[[] for _ in range(90)] for _ in range(2)]
for side in (RED,BLACK):
    prefix="r" if side==RED else "b"
    for kind in (K,A,B,N,P):
        p=side|kind
        for s in range(90):
            r,c=divmod(s,9)
            if kind==P:
                offsets=[(-1 if side==RED else 1,0)]
                if (r<=4 if side==RED else r>=5):
                    offsets += [(0,-1),(0,1)]
            else:
                offsets={K:rules.STRAIGHT,A:rules.DIAGONAL,B:rules.ELEPHANT,N:rules.HORSE}[kind]
            entries=[]
            for dr,dc in offsets:
                tr,tc=r+dr,c+dc
                t=square(tr,tc)
                if t<0 or (kind in (K,A) and not rules.palace(prefix,tr,tc)):
                    continue
                if kind==B and (tr<5 if side==RED else tr>4):
                    continue
                block=-1
                if kind==N:
                    block=square(r+dr//2,c) if abs(dr)==2 else square(r,c+dc//2)
                elif kind==B:
                    block=square(r+dr//2,c+dc//2)
                entries.append((t,block))
                ATTACKS[side>>3][t].append((s,p,block))
            STEPS[p][s]=tuple(entries)
STEPS=tuple(tuple(v) for v in STEPS)
ATTACKS=tuple(tuple(tuple(v) for v in side) for side in ATTACKS)


def decode(move):
    return (*divmod(move>>7,9), *divmod(move&127,9))


def encode(move):
    r,c,tr,tc=move
    return ((r*9+c)<<7)|(tr*9+tc)


def position_hash(flat, side):
    key=FLIP if side==BLACK else 0
    for s,p in enumerate(flat):
        if p:
            key ^= Z[p][s]
    return key


def irreversible_stamp(flat):
    # A capture reduces occupancy; a forward pawn move increases total pawn
    # advancement while occupancy is unchanged. Earlier positions across
    # either boundary cannot recur. Sideways crossed-pawn moves are reversible.
    return (sum(bool(p) for p in flat),
            sum(9-ROWS[s] if p==P else ROWS[s] for s,p in enumerate(flat) if p&7==P))


def history_position(text):
    side,raw=text.split(":",1)
    flat=[CODE[p] for p in raw.split(",")]
    return position_hash(flat,RED if side=="red" else BLACK),irreversible_stamp(flat)


def rep_token(key,count):
    # Non-linear count-sensitive history fingerprint, used to avoid reusing
    # cached scores from a different repetition context.
    n=(key+count*0x9E3779B97F4A7C15)&MASK
    n=((n^(n>>30))*0xBF58476D1CE4E5B9)&MASK
    return n^(n>>27)


class Position:
    def __init__(self, game):
        self.b=[CODE[p] for row in game["board"] for p in row]
        self.side=RED if game["currentSide"]=="red" else BLACK
        self.kings=[self.b.index(K),self.b.index(BLACK|K)]
        self.masks=[0,0]
        self.piece_masks=[0]*16
        self.mg=self.eg=self.phase=0
        for s,p in enumerate(self.b):
            if p:
                self.masks[p>>3] |= BITS[s]
                self.piece_masks[p] |= BITS[s]
                self.mg+=MG[p][s]
                self.eg+=EG[p][s]
                self.phase+=PHASE[p&7]
        self.key=position_hash(self.b,self.side)
        stamp=irreversible_stamp(self.b)
        self.counts={}
        self.signature=0
        for text,count in game.get("positions",{}).items():
            key,prior_stamp=history_position(text)
            self.counts[key]=count
            if prior_stamp==stamp:
                self.signature^=rep_token(key,count)
        if self.key not in self.counts:
            self.counts[self.key]=1
            self.signature^=rep_token(self.key,1)
        self.quiet=game.get("quietMoves",0)

    def checked(self, side, king=None):
        b=self.b
        if king is None:
            king=self.kings[side>>3]
        enemy=side^8
        for i,ray in enumerate(RAYS[king]):
            screen=False
            for t in ray:
                p=b[t]
                if not p:
                    continue
                if screen:
                    if p==(enemy|C):
                        return True
                    break
                if p==(enemy|R) or (i<2 and p==(enemy|K)):
                    return True
                screen=True
        for s,p,block in ATTACKS[enemy>>3][king]:
            if b[s]==p and (block<0 or not b[block]):
                return True
        return False

    def iter_pseudo(self, side, captures=False):
        b=self.b
        occupied=self.masks[side>>3]
        while occupied:
            bit=occupied&-occupied
            occupied^=bit
            s=bit.bit_length()-1
            p=b[s]
            kind=p&7
            head=s<<7
            if kind==R:
                for ray in RAYS[s]:
                    for t in ray:
                        target=b[t]
                        if target:
                            if target&8!=side and target&7!=K:
                                yield head|t
                            break
                        if not captures:
                            yield head|t
            elif kind==C:
                for ray in RAYS[s]:
                    screen=False
                    for t in ray:
                        target=b[t]
                        if screen:
                            if target:
                                if target&8!=side and target&7!=K:
                                    yield head|t
                                break
                        elif target:
                            screen=True
                        elif not captures:
                            yield head|t
            else:
                for t,block in STEPS[p][s]:
                    target=b[t]
                    if target and (target&8==side or target&7==K):
                        continue
                    if (not captures or target) and (block<0 or not b[block]):
                        yield head|t
    def pseudo(self, side, captures=False):
        return list(self.iter_pseudo(side,captures))

    def legal(self, move, side):
        s,t=move>>7,move&127
        b=self.b
        p,cap=b[s],b[t]
        b[s],b[t]=0,p
        safe=not self.checked(side,t if p&7==K else None)
        b[s],b[t]=p,cap
        return safe

    def legal_moves(self, side, captures=False):
        return [m for m in self.pseudo(side,captures) if self.legal(m,side)]

    def has_legal(self, side):
        return any(self.legal(m,side) for m in self.iter_pseudo(side))

    def push(self, move, side, quiet):
        s,t=move>>7,move&127
        b=self.b
        p,cap=b[s],b[t]
        b[s],b[t]=0,p
        king=p&7==K
        if self.checked(side,t if king else None):
            b[s],b[t]=p,cap
            return None
        color=side>>3
        old_key=self.key
        old_sig=self.signature
        self.masks[color]^=BITS[s]|BITS[t]
        self.piece_masks[p]^=BITS[s]|BITS[t]
        if cap:
            self.masks[color^1]^=BITS[t]
            self.piece_masks[cap]^=BITS[t]
        if king:
            self.kings[color]=t
        self.mg+=MG[p][t]-MG[p][s]-MG[cap][t]
        self.eg+=EG[p][t]-EG[p][s]-EG[cap][t]
        self.phase-=PHASE[cap&7]
        key=old_key^FLIP^Z[p][s]^Z[p][t]^Z[cap][t]
        self.key=key
        count=self.counts.get(key,0)
        self.counts[key]=count+1
        if cap or (p&7==P and ROWS[s]!=ROWS[t]):
            self.signature=rep_token(key,count+1)
        else:
            if count:
                self.signature^=rep_token(key,count)
            self.signature^=rep_token(key,count+1)
        return p,cap,old_key,old_sig,0 if cap or p&7==P else quiet+1

    def pop(self, move, undo):
        s,t=move>>7,move&127
        p,cap,key,sig,_=undo
        self.b[s],self.b[t]=p,cap
        color=p>>3
        self.masks[color]^=BITS[s]|BITS[t]
        self.piece_masks[p]^=BITS[s]|BITS[t]
        if cap:
            self.masks[color^1]^=BITS[t]
            self.piece_masks[cap]^=BITS[t]
        if p&7==K:
            self.kings[color]=s
        self.mg-=MG[p][t]-MG[p][s]-MG[cap][t]
        self.eg-=EG[p][t]-EG[p][s]-EG[cap][t]
        self.phase+=PHASE[cap&7]
        count=self.counts[self.key]-1
        if count:
            self.counts[self.key]=count
        else:
            del self.counts[self.key]
        self.key,self.signature=key,sig

    def evaluate(self, side):
        # Taper material/position by remaining attacking material. Additional
        # cheap mobility/coordination terms reward freeing rooks and horses,
        # connected crossed pawns, and keeping defensive pieces near the king.
        phase=min(MAX_PHASE,self.phase)
        score=(self.mg*phase+self.eg*(MAX_PHASE-phase))//MAX_PHASE
        b=self.b
        masks=self.piece_masks
        for color in (RED,BLACK):
            extra=0
            horses=masks[color|N]
            while horses:
                bit=horses&-horses
                horses^=bit
                s=bit.bit_length()-1
                free=0
                for t,block in STEPS[color|N][s]:
                    q=b[t]
                    if not b[block] and (not q or q&8!=color):
                        free+=1
                extra+=free*5
            rooks=masks[color|R]
            while rooks:
                bit=rooks&-rooks
                rooks^=bit
                s=bit.bit_length()-1
                extra+=sum(5 for ray in RAYS[s] if ray and not b[ray[0]])
            pawns=masks[color|P]&CROSSED[color>>3]
            extra+=30*((pawns&~RIGHT_EDGE)&(pawns>>1)).bit_count()
            score+=extra if color==RED else -extra
        return score if side==RED else -score
