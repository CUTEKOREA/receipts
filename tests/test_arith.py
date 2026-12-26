import copy
import os
import sys
import tempfile
import unittest
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from arith import check, evaluate, numbers_in  # noqa: E402
from verify import verify_document  # noqa: E402

WHELK = (
    "2024년 참골뱅이 어획 35,744톤 가운데 영국이 16,511톤, 프랑스가 7,696톤, "
    "캐나다가 5,410톤, 아일랜드가 4,590톤을 잡았다."
)
SHARE = "이 넷이 전체의 94.5%다."
EXPR = "(16511+7696+5410+4590)/35744*100"


class ArithTests(unittest.TestCase):
    def test_numbers_in(self):
        self.assertEqual(numbers_in("35,744톤과 7.91%, 2024년"), {Decimal("35744"), Decimal("7.91"), Decimal("2024")})

    def test_whelk_share_mismatch_and_fixed_text_consistent(self):
        known = numbers_in(WHELK)
        wrong = check({"expr": EXPR, "stated": "94.5"}, SHARE, known)
        self.assertEqual((wrong["status"], wrong["computed"]), ("mismatch", "95.700"))
        right = check({"expr": EXPR, "stated": "95.7"}, "이 넷이 전체의 95.7%다.", known)
        self.assertEqual(right["status"], "consistent")

    def test_precision_follows_stated(self):
        known = numbers_in("1 3")
        self.assertEqual(check({"expr": "1/3*100", "stated": "33"}, "33%", known)["status"], "consistent")
        self.assertEqual(check({"expr": "1/3*100", "stated": "33.4"}, "33.4%", known)["status"], "mismatch")

    def test_invalid_inputs(self):
        known = numbers_in(WHELK)
        cases = [
            ({"expr": "(16511+9999)/35744*100", "stated": "94.5"}, "operands not in the text"),
            ({"expr": EXPR, "stated": "96.1"}, "not written in the sentence"),
            ({"expr": "__import__('os')", "stated": "94.5"}, "only numbers"),
            ({"expr": "1/0", "stated": "94.5"}, "division by zero"),
            ({"expr": EXPR}, "must be strings"),
        ]
        for entry, detail in cases:
            result = check(entry, SHARE, known | {Decimal(0)})
            self.assertEqual(result["status"], "invalid", entry)
            self.assertIn(detail, result["detail"])

    def test_evaluate_rejects_names_and_power(self):
        for expr in ("a+1", "2**10", "abs(-1)", "1 if 1 else 2"):
            with self.assertRaises(ValueError):
                evaluate(expr)

    def test_verify_marks_mismatch_contradicted(self):
        document = {
            "schema": "receipts/1",
            "sentences": [
                {"id": "s1", "text": WHELK, "verdict": "not_a_claim", "receipts": []},
                {"id": "s2", "text": SHARE, "verdict": "not_a_claim", "receipts": [],
                 "checks": [{"expr": EXPR, "stated": "94.5"}]},
            ],
        }
        # The same document with the right figure exits 0, so only the mismatch can fail the run.
        right = copy.deepcopy(document)
        right["sentences"][1]["text"] = SHARE.replace("94.5", "95.7")
        right["sentences"][1]["checks"][0]["stated"] = "95.7"
        with tempfile.TemporaryDirectory() as temporary:
            verified, problems, exit_problem = verify_document(
                right, os.path.join(temporary, "s"), os.path.join(temporary, "r.json"), offline=True
            )
        self.assertEqual(verified["summary"]["checks"], {"consistent": 1, "mismatch": 0, "invalid": 0})
        self.assertFalse(exit_problem, problems)
        with tempfile.TemporaryDirectory() as temporary:
            verified, problems, exit_problem = verify_document(
                document, os.path.join(temporary, "s"), os.path.join(temporary, "r.json"), offline=True
            )
        s2 = verified["sentences"][1]
        self.assertEqual(s2["effective"], "contradicted")
        self.assertIn("math_mismatch", s2["flags"])
        self.assertEqual(verified["summary"]["checks"], {"consistent": 0, "mismatch": 1, "invalid": 0})
        self.assertTrue(exit_problem)
        self.assertTrue(any("math_mismatch" in line for line in problems))


if __name__ == "__main__":
    unittest.main()


class ArithReviewRegressionTests(unittest.TestCase):
    def test_sign_exact_literals_and_long_decimals(self):
        self.assertEqual(check({"expr": "2+1", "stated": "3"}, "2 plus 1 is -3.", numbers_in("2 1"))["status"], "invalid")
        self.assertEqual(check({"expr": "2-5", "stated": "-3"}, "2 minus 5 is -3.", numbers_in("2 5"))["status"], "consistent")
        self.assertEqual(check({"expr": "2024-2020", "stated": "4"}, "From 2020-2024, 4 years.", numbers_in("2020-2024"))["status"], "consistent")
        big = "9007199254740993.0-9007199254740992.0"
        self.assertEqual(check({"expr": big, "stated": "0"}, "the gap is 0.", numbers_in(big))["status"], "mismatch")
        long_stated = "0." + "3" * 40
        result = check({"expr": "1/3", "stated": long_stated}, "1 / 3 = {}".format(long_stated), numbers_in("1 3"))
        self.assertIn(result["status"], ("consistent", "invalid"))


class ArithReview6Tests(unittest.TestCase):
    def test_attached_sign_and_big_exact_sums(self):
        self.assertEqual(check({"expr": "2+1", "stated": "3"}, "2 더하기 1의 결과는-3이다.", numbers_in("2 1"))["status"], "invalid")
        n = 10 ** 60
        text = "{} {} 0".format(n, n + 1)
        self.assertEqual(check({"expr": "{}+1-{}".format(n + 1, n), "stated": "0"}, text, numbers_in(text))["status"], "mismatch")


class ArithReview7Tests(unittest.TestCase):
    def test_number_before_comma_and_exponent_literals(self):
        text = "The total is 3.2, from adding 2 and 1."
        self.assertEqual(check({"expr": "2+1", "stated": "3.2"}, text, numbers_in(text))["status"], "mismatch")
        self.assertEqual(check({"expr": "2+1", "stated": "3"}, text, numbers_in(text))["status"], "invalid")
        text = "The total is 3, from adding 2 and 1."
        self.assertEqual(check({"expr": "2+1", "stated": "3"}, text, numbers_in(text))["status"], "consistent")
        self.assertEqual(check({"expr": "1e100+1-1e100", "stated": "0"}, "0 and 1", numbers_in("0 1"))["status"], "invalid")
