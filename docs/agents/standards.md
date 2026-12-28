<!-- devloop: 0.242.0 508737215 -->
# Coding rules

The rules of this project beyond what a tool enforces.

- The tool never overwrites a file in iCloud Drive that it did not write itself.
- A route that reads or writes the user's data requires the per-install secret.
- A problem shown on the page stays until an attempt succeeds.
- A test of a refusal uses an input that only that check rejects.
