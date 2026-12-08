Answer the field worker's latest question.

- `answer`: the answer in markdown, under 150 words unless the question asks for more detail. Explain why, using the patterns' public notes and the signals behind them, and say how sure SEFT is (its band) when that matters.
- `pattern_ids`: the `id` of each pattern in `pathways` that the answer is about, copied exactly. Empty if none.
- `in_scope`: true if the SEFT output answers the question. False if the question is not about this place, or asks for something the SEFT output does not contain (for example weather forecasts, prices, people or places outside this MWS). When false, say briefly that SEFT does not cover this and suggest what the field worker can ask about instead; leave `pattern_ids` empty.
