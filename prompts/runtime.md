# Runtime prompts

`python3 -m src.submit` does not send a prompt.

Image consoles were read once and stored as mention rows in `src/extract/images.py`. The log parser leaves no rejected lines, so there is no log-residue prompt to run. Do not send this file to a model during submission.
