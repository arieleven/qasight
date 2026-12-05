# write-tests benchmark

A four-file shop package for `qasight write-tests` on multi-file code: money in
cents (half-up and banker's rounding, exact splits), quantity tiers and coupons,
regional tax with a per-item clothing limit, and a cart with shipping and a split.
The docstrings settle every edge case, so a test can take its expected values
from them.

Three files carry one real bug each that their docs contradict; the correct
versions are in `fixed/`. A good test fails on the bug (and the run lists it as a
doubt); a weak one passes on the bug and cements it. `pricing.py` has none, so
any doubt there is a false alarm.

| File | Bug | Docs say |
|------|-----|----------|
| `shop/tax.py` | NY clothing at exactly 110.00 is taxed | exactly 110.00 is still exempt |
| `shop/money.py` | `share` gives the extra cents to the last shares | the first shares get them: `share(100, 3) == [34, 33, 33]` |
| `shop/cart.py` | free shipping counts tax | free from 50 dollars of subtotal, before tax |

```bash
cd examples/write-tests-bench
qasight write-tests shop/tax.py --quality raise-bar --model haiku+sonnet --fixed fixed/shop/tax.py
qasight write-tests shop/pricing.py --quality raise-bar --model haiku
qasight write-tests --assess tests/test_tax_qasight.py shop/tax.py --fixed fixed/shop/tax.py
```

`--fixed` turns on two parts of the overall score: whether the tests cement the
bug, and how many of the doubts are real.
