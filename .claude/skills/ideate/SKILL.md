---
name: ideate
description: Generate novel, checked ideas on a topic end to end - mine gaps from real papers, apply named creative moves, check each idea against the literature and return the top ideas with labels and first experiments. Use for /ideate or "give me new ideas on X".
---

# /ideate

The whole IdeaGraph method in one skill: ideas that differ by construction,
each checked against real papers before anyone calls it new. It runs the
same agents the app runs, through the IdeaGraph MCP server (`.mcp.json`).

## Input
A topic in plain words. Optional: who it is for (student, lab, startup), a
budget or time limit, ideas to avoid.

## Steps
1. **Gaps first** (`/gap-mine`). Call `mcp__ideagraph__find_gaps` on the topic.
   Keep the 3–5 best gaps with their papers. If no paper source answered, say
   so and continue from the topic alone.
2. **Ideas from the engine.** Call `mcp__ideagraph__generate_ideas` with
   `effort: "quick"` (about a minute) or `"balanced"` when the person wants
   the best set. If the result says `"demo": true`, tell the person the ideas
   are placeholders until an AI key is set, and do the next step yourself.
3. **Creative moves on purpose** (`/creative-ops`). Add ideas the engine's set
   does not cover: one `creative_move` with `scamper`, one with
   `option_matrix`, and one `revive` aimed at a gap from step 1. Each idea
   must use a different mechanism from the others.
4. **Check every idea** (`/novelty-check`). Call `mcp__ideagraph__check_novelty`
   on each new idea from step 3 (the engine's ideas already carry a label).
   Drop or rework ideas that come back Known, unless the closest paper is
   worth building on, then say so.
5. **Pick and present 5.** Order by: New before Adjacent before Known,
   then by how cheap the first experiment is. For each idea write:
   - the idea in one plain sentence
   - its label and the closest real paper (title, year, link)
   - why it is new, in one line
   - the first experiment: metric, the strongest cheap baseline, and what
     result would prove it wrong
   - which agent or move produced it

## Rules
- Never cite a paper a tool did not return in this session.
- Unchecked is never New. If every source was down, every label is Unchecked
  and the answer says so at the top.
- Plain language: a first-year student or a founder must understand each line.
- Quote the cost before any `effort: "deep"` run; it makes many AI calls.
