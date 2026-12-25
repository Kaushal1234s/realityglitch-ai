"""Deterministic, seeded causal puzzles. No model may mutate the world."""
from itertools import combinations
import random

ROLES = [
    ("Historian", "Archive", "Why did it start?"),
    ("Futurist", "Forecast", "What must be restored?"),
    ("Investigator", "Signals", "Which systems influence each other?"),
    ("Hacker", "Console", "Which repairs can change the rules?"),
]
# Each graph is a DAG. Each node is true if all the listed inputs are true.
WORLDS = [
    {"name":"The Midnight Carnival","subtitle":"A carnival lost its rhythm. Restore its three attractions before dawn.",
     "inputs":["Clock relay","Mirror circuit","Music coil","Ticket scanner"],
     "branches":[("Ferris wheel",["Clock relay","Music coil"]),("Lantern parade",["Mirror circuit","Music coil"]),("Gate lights",["Clock relay","Mirror circuit"])],
     "decoy":"Ticket scanner","theme":"carnival"},
    {"name":"The Floating Library","subtitle":"Gravity misfired inside an impossible archive. Bring the reading rooms back online.",
     "inputs":["Gravity anchor","Ink pump","Index prism","Bookmark beacon"],
     "branches":[("Reading hall",["Gravity anchor","Index prism"]),("Book elevator",["Gravity anchor","Ink pump"]),("Story vault",["Ink pump","Index prism"])],
     "decoy":"Bookmark beacon","theme":"library"},
    {"name":"The Moonlight Bakery","subtitle":"The ovens are baking backwards. Repair the town's most unusual breakfast.",
     "inputs":["Hourglass","Recipe lens","Heat crystal","Apron badge"],
     "branches":[("Croissant oven",["Hourglass","Heat crystal"]),("Dough mixer",["Recipe lens","Hourglass"]),("Pastry display",["Recipe lens","Heat crystal"])],
     "decoy":"Apron badge","theme":"bakery"},
    {"name":"The Upside-Down Station","subtitle":"Trains arrive before they depart. Reconnect the platform systems.",
     "inputs":["Time switch","Track compass","Signal battery","Poster screen"],
     "branches":[("Departure board",["Time switch","Signal battery"]),("Platform lift",["Track compass","Signal battery"]),("Arrival clock",["Time switch","Track compass"])],
     "decoy":"Poster screen","theme":"station"},
]

def evaluate(puzzle, repaired=()):
    state={key:(val or key in repaired) for key,val in puzzle["initial"].items()}
    for name, prereq in puzzle["branches"]:
        state[name]=all(state[p] for p in prereq)
    return state

def restore(puzzle, repaired=()):
    state=evaluate(puzzle,repaired)
    return all(state[t] for t in puzzle["targets"])

def solve(puzzle):
    for n in range(len(puzzle["inputs"])+1):
        winners=[list(s) for s in combinations(puzzle["inputs"],n) if restore(puzzle,s)]
        if winners:return winners
    return []

def generate(seed):
    rng=random.Random(seed)
    world=rng.choice(WORLDS)
    inputs=world["inputs"][:];rng.shuffle(inputs)
    essential=[i for i in inputs if i!=world["decoy"]]
    broken=rng.sample(essential,2)
    initial={i:i not in broken for i in inputs}
    # The decoy is also broken, visually indistinguishable from real faults.
    initial[world["decoy"]]=False
    branches=world["branches"][:];rng.shuffle(branches)
    puzzle={**world,"inputs":inputs,"branches":branches,"initial":initial,
            "targets":[b[0] for b in branches],"budget":2}
    targets=puzzle["targets"]
    clues=[
      ("Historian","H1",f"Archive scan: {', '.join(i for i in inputs if not initial[i])} are offline."),
      ("Historian","H2",f"Archive scan: {', '.join(i for i in inputs if initial[i])} already operates."),
      ("Futurist","F1",f"The successful future has all three attractions online: {', '.join(targets)}."),
      ("Futurist","F2","A working future needs no more than two repairs. An offline device can be irrelevant."),
      ("Investigator","I1",f"{branches[0][0]} works only if both {branches[0][1][0]} and {branches[0][1][1]} work."),
      ("Investigator","I2",f"{branches[1][0]} requires {' and '.join(branches[1][1])}; {branches[2][0]} requires {' and '.join(branches[2][1])}."),
      ("Hacker","K1","A patch turns exactly one chosen input on. It cannot directly change an attraction."),
      ("Hacker","K2","The team has two patch slots. Installing a patch on a working device wastes a slot."),
    ]
    puzzle["clues"]=[{"role":role,"id":cid,"text":body} for role,cid,body in clues]
    assert len(solve(puzzle))==1 and len(solve(puzzle)[0])==puzzle["budget"]
    return puzzle

def public_puzzle(puzzle):
    return {k:puzzle[k] for k in ("name","subtitle","inputs","targets","budget","theme")}

def result(puzzle, repairs):
    if len(repairs)!=len(set(repairs)) or any(r not in puzzle["inputs"] for r in repairs) or len(repairs)>puzzle["budget"]:
        raise ValueError("Invalid repairs")
    state=evaluate(puzzle,repairs)
    return {"success":restore(puzzle,repairs),"state":state,"solution":solve(puzzle)[0],
            "repairs":list(repairs),"dependencies":puzzle["branches"]}
