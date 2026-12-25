import unittest
from game import generate, solve, restore, evaluate, result, public_puzzle

class PuzzleTests(unittest.TestCase):
    def test_many_seeds_unique_minimal(self):
        worlds=set()
        for seed in range(500):
            p=generate(seed);worlds.add(p["name"]);answer=solve(p)
            self.assertEqual(len(answer),1);self.assertEqual(len(answer[0]),2)
            self.assertTrue(restore(p,answer[0]))
            self.assertFalse(restore(p,answer[0][:1]))
            self.assertFalse(restore(p,[]))
        self.assertEqual(len(worlds),4)
    def test_no_solution_leak(self):
        p=public_puzzle(generate(3))
        self.assertFalse({"initial","clues","branches","decoy","solution"}&p.keys())
    def test_bad_patches(self):
        p=generate(1)
        for value in [["unknown"],[p["inputs"][0]]*2,p["inputs"]]:
            with self.assertRaises(ValueError):result(p,value)
    def test_wrong_answer(self):
        p=generate(5);self.assertFalse(result(p,[p["decoy"],solve(p)[0][0]])["success"])
