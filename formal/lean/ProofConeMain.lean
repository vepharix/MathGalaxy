import KnowledgeGalaxy.ExtractProofCone

private def nameFromString (value : String) : Lean.Name :=
  value.splitOn "." |>.foldl Lean.Name.str Lean.Name.anonymous

/-- usage: OUTPUT_PATH SCOPE MODULE[,MODULE...] DECLARATION... -/
unsafe def main (args : List String) : IO UInt32 := do
  match args with
  | outputPath :: scope :: modules :: targets@(_ :: _) =>
      let moduleNames := (modules.splitOn ",").filter (· ≠ "") |>.map nameFromString
      KnowledgeGalaxy.ProofCone.extract outputPath scope moduleNames.toArray targets.toArray
      return 0
  | _ =>
      IO.eprintln "usage: proof-cone OUTPUT_PATH SCOPE MODULE[,MODULE...] DECLARATION..."
      return 2
