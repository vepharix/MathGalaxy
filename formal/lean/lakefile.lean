import Lake
open Lake DSL

package «knowledge-galaxy-lean» where
  version := v!"0.1.0"

require mathlib from git
  "https://github.com/leanprover-community/mathlib4" @
  "9bb5e306206014ecee5f033738bb5a6a8490d5c9"

-- The extractors are compiled and run by the run-*.ps1 scripts with `lean -o` / `lean --run`.
@[default_target]
lean_lib KnowledgeGalaxy where
