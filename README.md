# knowledge-kit

En verktygslåda för källbelagda kunskapspaket. Arbetssättet kommer från Legal Pathways
(`legal-pathways-skill`), som inte har ändrats.

| Del | Plats | Läge |
|---|---|---|
| Motorn `kp` (validering, regler, export, granskningsimport) | `engine/` | klar (del 1) |
| Mallen (GitHub Template Repository) | `../knowledge-package-template/` (eget repo) | klar (del 1) |
| MCP-server (skrivskyddad, stdio) | `engine/` (`kp mcp`, se `engine/docs/mcp.md`) | klar (del 2) |
| Granskningswebb | `engine/src/kpkit/review_web/` (`kp review-web`, se `engine/docs/review-web.md`) | klar (del 3) |
| Skills: `/create-knowledge-package`, `/create-knowledge-mcp`, `/create-knowledge-review-web` | `skills/` | del 4 |

Mallen ligger i ett eget repo bredvid verktygslådan, eftersom ett Template Repository måste ha mallen i
repots rot.
