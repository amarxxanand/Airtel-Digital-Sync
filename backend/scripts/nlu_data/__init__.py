"""Hand-written multilingual content for the synthetic NLU training set (scripts/build_nlu_dataset.py).

One module per language variant: ``lang_<code>.py`` with code in ``schema.LANG_CODES``. The interface every
module must follow, and its validator, live in ``schema.py``. The content is synthetic: it never contains
real customer messages, KYC data or PII, and it must not copy sentences from the evaluation fixture
(tests/fixtures/advisor_nlu_eval.json); the builder also drops any generated text that matches one.
"""
