# Generated tools

The agent creates individual Python modules here for capabilities missing from its tool registry. Generated tools may import installed Python libraries. Copying is one example of a tool, not a fixed capability limit. Shell and subprocess imports are blocked, but generated Python tools can perform other actions supported by their imported libraries; inspect code before reuse.

`manifest.json` stores each tool's description and input schema. Remove a tool by deleting its module and matching registry entry.
