"""Write tests with a staged pipeline and measure what each level buys.

``qasight write-tests FILE --quality write|review|bug-hunt`` runs the steps of
:mod:`.levels` (:mod:`.pipeline`), scores the result against planted bugs
(:mod:`.mutation`) and keeps tokens and quality for the cost and quality curve
(:mod:`.store`, ``GET /api/v1/test-writing/curve``).
"""
