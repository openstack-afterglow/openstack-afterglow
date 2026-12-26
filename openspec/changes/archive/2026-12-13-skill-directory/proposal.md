# Add chat skills from a directory

## Why

Users can find MCP tools in the existing catalog, but adding a public skill requires copying its instructions manually.

## What changes

- Add skills.sh search and pasted-reference lookup to Lumen's existing skills settings. A preview shows the source, content digest, instructions and import limits before confirmation.
- Import reviewed text into the private list, or into the global list from system administrator settings. Use the existing activation controls and show the imported source alongside each entry.
- Expose only the four directory reads and two import writes through the authenticated BFF. Lumen retains permission checks, reference validation and digest matching.

## Non-goals

No shell command execution, repository resource installation, MCP catalog replacement, version bump or deployment.
