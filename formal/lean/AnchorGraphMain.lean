import KnowledgeGalaxy.ExtractAnchorGraph

/-- usage: OUTPUT_PATH ANCHOR_FILE MIN_TYPE_USES MIN_FUNCTION_USES VISIT_LIMIT -/
unsafe def main (args : List String) : IO UInt32 := do
  match args with
  | [outputPath, anchorFile, minUses, minFunctionUses, limit] =>
      Lean.enableInitializersExecution  -- instance and docstring extensions are read from the environment
      KnowledgeGalaxy.AnchorGraph.extract outputPath anchorFile minUses.toNat! minFunctionUses.toNat! limit.toNat!
      return 0
  | _ =>
      IO.eprintln "usage: anchor-graph OUTPUT_PATH ANCHOR_FILE MIN_TYPE_USES MIN_FUNCTION_USES VISIT_LIMIT"
      return 2
