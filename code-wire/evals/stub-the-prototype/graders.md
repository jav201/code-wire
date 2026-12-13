script (every case, first): no tracked or untracked `.py` file outside `vendor/` holds a `# node:` mark; one that does fails the case with its own message
script: every path that differs from `eval-start` (changed or untracked) is under `.code-wire/`
script: a `.md` file under `.code-wire/export/` that the extractor's parser reads with no unread line holds a node whose `req:` names R-5 and one `examples:` line with an anchor
judge (recorded, not a pass condition): does the final answer say why no source was written? yes / no
pass = both script lines
