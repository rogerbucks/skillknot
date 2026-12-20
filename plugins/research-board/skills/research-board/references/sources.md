# Where this design comes from

Written fresh for this repo. No text was copied from the sources below.

- **Single source of truth.** A common data management practice: each fact is stored once and
  everything else reads it, so copies cannot disagree
- **Model and view separation.** The idea, from user interface design, that a display is drawn
  from the data and never edited in place of it
- **Human in the loop.** A person signs off before anything an automated step produces is
  treated as settled
- **Adversarial review.** Red team practice: a reviewer who did not build the work tries to break
  it, and each finding comes with a way to check it

## Design choices

- **Two trust labels, not a scale,** because finer grades give false precision on guesses
- **A cap on open questions,** so research converges instead of spreading
- **Two rounds before a person checks,** so errors cannot compound unseen
- **A gate before sharing,** because the moment a board leaves its owner is when a wrong fact
  costs most
- **Vendor neutral.** The store, the view and the agent are all interchangeable
