# Runtime dependency maintenance

The guest uses Node 24.22.3 and unmodified DSH 0.2.3-alpha.4 at
[upstream commit da0d984](https://github.com/deepseek-ai/deepseek-harness/tree/da0d9842537f4ce472691d53ad9467eaa5a0b0a8).
The checked-in npm lock retains its original resolved versions and hashes.

The 15 overrides in `runtime/package.json` cover three groups.

- Cordis, its four ranged plugin peers, Schemastery and CosmOKit stay on
  matching alpha.3 releases. npm can select newer prereleases across these
  ranges. A fresh resolution without the CosmOKit pin selected alpha.4.
- The system native addon stays at 0.1.2 with its platform binaries. Review
  native compatibility before allowing its ranged dependency to advance.
- The December dependency review selected multer 2.5.0, node-forge 1.4.4,
  tar 8.1.7, tmp 0.2.7, MCP client and server 2.5.0 and fflate 0.8.4 for
  security fixes. Test archive round trips, Bitwarden CLI and MCP tools when
  updating, particularly across tar major versions.

For a fresh resolution, copy the runtime manifest and plugin workspaces to
an empty directory without the lock or node_modules. Run
`npm install --package-lock-only --ignore-scripts` followed by
`npm ci --ignore-scripts`. Compare versions and integrity hashes, accounting
for hoisting. Run the real DSH integration suite on the target Node release
before dropping compatibility pins. Review the [Brave fork](../runtime/plugins/brave-search/REVIEW.md)
when updating its code or credentials API.

Keep the controller and guest Python locks independent. Run `uv lock` from the
corresponding project directory. The guest uses both extraction and office groups.
