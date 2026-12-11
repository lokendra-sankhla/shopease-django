from decimal import Decimal
from django.test import SimpleTestCase
from django.template import Context, Template
from .templatetags.money import inr


class IndianRupeeFormatTests(SimpleTestCase):

    def test_indian_grouping(self):
        self.assertEqual(inr(456789), "4,56,789")
        self.assertEqual(inr(Decimal("1234567")), "12,34,567")
        self.assertEqual(inr(Decimal("123456789")), "12,34,56,789")

    def test_small_amounts_have_no_separator(self):
        self.assertEqual(inr(0), "0")
        self.assertEqual(inr(999), "999")
        self.assertEqual(inr(1000), "1,000")
        self.assertEqual(inr(99999), "99,999")
        self.assertEqual(inr(100000), "1,00,000")

    def test_minus_two_hides_zero_decimals(self):
        self.assertEqual(inr(Decimal("456789.00")), "4,56,789")
        self.assertEqual(inr(Decimal("456789.50")), "4,56,789.50")
        self.assertEqual(inr(Decimal("0.5")), "0.50")

    def test_two_always_shows_decimals(self):
        self.assertEqual(inr(Decimal("456789"), "2"), "4,56,789.00")
        self.assertEqual(inr(Decimal("1299.9"), "2"), "1,299.90")

    def test_rounding_and_negative(self):
        self.assertEqual(inr(Decimal("10.005"), "2"), "10.01")
        self.assertEqual(inr(Decimal("-123456.5")), "-1,23,456.50")

    def test_empty_and_bad_values(self):
        self.assertEqual(inr(None), "")
        self.assertEqual(inr(""), "")
        self.assertEqual(inr("abc"), "abc")

    def test_works_in_a_template_without_load(self):
        html = Template("₹{{ amount|inr }} / ₹{{ amount|inr:'2' }}").render(Context({"amount": Decimal("456789")}))

        self.assertEqual(html, "₹4,56,789 / ₹4,56,789.00")
