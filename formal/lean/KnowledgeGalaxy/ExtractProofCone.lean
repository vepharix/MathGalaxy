import Lean

open Lean

/-!
Proof-cone extraction for proof-route overlays.

Starting from one or more target declarations, the extractor walks every constant used in a
declaration type or in its definition/proof value, transitively, inside the imported fixed-version
environment. It records each reached declaration once, with its module and Lean kind, and every
distinct reference as `source → user`. The output is formal evidence only: it does not create
nodes, H, D or R, and a proof route built from it never enters layout.

Edges are written as one flat array of triples `source_index, user_index, flags`, where flag bit 1
marks a type reference and bit 2 a definition/proof-value reference.
-/

namespace KnowledgeGalaxy.ProofCone

private def nameFromString (value : String) : Name :=
  value.splitOn "." |>.foldl Name.str Name.anonymous

private def declarationKind : ConstantInfo → String
  | .axiomInfo _ => "axiom"
  | .defnInfo _ => "definition"
  | .thmInfo _ => "theorem"
  | .opaqueInfo _ => "opaque"
  | .quotInfo _ => "quotient"
  | .inductInfo _ => "inductive"
  | .ctorInfo _ => "constructor"
  | .recInfo _ => "recursor"

private def moduleOf (env : Environment) (name : Name) : String :=
  match env.getModuleIdxFor? name with
  | some index => env.header.moduleNames[index.toNat]!.toString
  | none => "<unknown>"

/-- Breadth-first closure over type and value references. -/
private def closure (env : Environment) (targets : Array Name) :
    Except String (Array Name × Array Nat) := do
  let mut index : Std.HashMap Name Nat := {}
  let mut order : Array Name := #[]
  for target in targets do
    unless env.contains target do
      throw s!"declaration not found in imported environment: {target}"
    unless index.contains target do
      index := index.insert target order.size
      order := order.push target
  let mut edges : Array Nat := #[]
  let mut cursor := 0
  while cursor < order.size do
    let user := order[cursor]!
    let userIndex := cursor
    cursor := cursor + 1
    let some info := env.find? user | continue
    let valueRefs := match info.value? (allowOpaque := true) with
      | some value => value.getUsedConstants
      | none => #[]
    let mut flags : Std.HashMap Name Nat := {}
    let mut sources : Array Name := #[]
    for source in info.type.getUsedConstants do
      if source != user && !flags.contains source then
        sources := sources.push source
      flags := flags.insert source 1
    for source in valueRefs do
      if source == user then continue
      match flags.get? source with
      | some flag => flags := flags.insert source (flag ||| 2)
      | none =>
        sources := sources.push source
        flags := flags.insert source 2
    for source in sources do
      let sourceIndex ← match index.get? source with
        | some existing => pure existing
        | none => do
          let fresh := order.size
          index := index.insert source fresh
          order := order.push source
          pure fresh
      edges := edges.push sourceIndex |>.push userIndex |>.push (flags.getD source 0)
  return (order, edges)

unsafe def extract
    (outputPath : System.FilePath)
    (scope : String)
    (modules : Array Name)
    (targets : Array String) : IO Unit := do
  if targets.isEmpty then
    throw <| IO.userError "at least one target declaration is required"
  if modules.isEmpty then
    throw <| IO.userError "at least one module to import is required"
  let env ← importModules (modules.map fun module => { module }) {} 0 (loadExts := false)
  let targetNames := targets.map nameFromString
  let (order, edges) ← match closure env targetNames with
    | .ok result => pure result
    | .error message => throw <| IO.userError message
  let declarations := order.map fun name =>
    let kind := match env.find? name with
      | some info => declarationKind info
      | none => "missing"
    Json.arr #[toJson name.toString, toJson (moduleOf env name), toJson kind]
  let payload := Json.mkObj [
    ("schema_version", toJson "knowledge-galaxy.lean-proof-cone.1"),
    ("extractor", toJson "KnowledgeGalaxy.ProofCone transitive Expr.getUsedConstants over type and value"),
    ("toolchain", toJson "leanprover/lean4:v4.36.0-rc2"),
    ("source_revisions", Json.mkObj [
      ("lean-core", toJson "b35cb10cf2ced51a2fd1880cfdbf75c71ab7a35a"),
      ("mathlib", toJson "9bb5e306206014ecee5f033738bb5a6a8490d5c9")
    ]),
    ("extraction_scope", toJson scope),
    ("imported_modules", toJson (modules.map toString)),
    ("targets", toJson targets),
    ("declaration_fields", toJson #["name", "module", "kind"]),
    ("declarations", Json.arr declarations),
    ("edge_encoding", toJson "flat triples: source_index, user_index, flags (1 type reference, 2 value reference)"),
    ("edges", toJson edges)
  ]
  if let some parent := outputPath.parent then
    IO.FS.createDirAll parent
  IO.FS.writeFile outputPath payload.compress
  IO.println s!"proof cone: {order.size} declarations, {edges.size / 3} references, {targets.size} targets"

end KnowledgeGalaxy.ProofCone
