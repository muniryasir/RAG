# How well the search works

Measured on 56 questions about the demo files, with known results: 38 are answered by one passage, 8 by a picture, and 10 by nothing in the files. The demo library is small and the questions were written by the same people as the search, so read this as a check for changes, not as a promise for other libraries.

## Finding the right passage

| Method | In first place | In the first 3 | In the first 8 |
|---|---|---|---|
| Keywords only | 45% (17) | 71% (27) | 89% (34) |
| Meaning only | 68% (26) | 82% (31) | 97% (37) |
| Both, merged | 66% (25) | 84% (32) | 95% (36) |
| Both, merged and re-ranked | 87% (33) | 95% (36) | 97% (37) |

The answers are written from the first 8 passages.

## Finding the right picture by describing it

First place: 88% (7). In the first 3: 100% (8).

## Knowing when to answer

- Of 38 questions with an answer, 38 were let through to the answer step.
- Of 10 questions without one, 7 were stopped with "I couldn't find this" before any language model was asked. The others reach the answer step, where a language model can still say that the sources don't answer them.

## Where it still fails

- Right passage not in the first 3: until when can we use the stock image
- Right passage not in the first 3: tagline for gablewick
- Let through although the files have no answer: who is the CEO of Larkmere Tea
- Let through although the files have no answer: phone number of Gablewick Homes
- Let through although the files have no answer: office opening hours

Run it again with `python -m app.cli evaluate` after loading the demo.
