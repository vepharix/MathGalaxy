import Lean

open Lean

/-!
Anchor-graph extraction for the G4 catalog-driven star map (model paper section 39).

Input: a list of anchor declarations (catalog entries, famous theorems). The extractor also adds
documented candidates declared in `Mathlib.*` outside tool namespaces, counted by how many Mathlib
declarations mention them in their type:
* structures and classes, and other inductive types, with at least `minTypeUses`;
* definitions whose value is a type or a proposition (`Matrix`, `Ideal`, `Prime`), with at least `minTypeUses`;
* other definitions (functions such as `Real.exp`, `deriv`, `nhds` or `Set.image`) with at least
  `minFunctionUses`;
* named theorems: documented theorems whose docstring names the result in bold, as mathlib does for
  `**Rolle's theorem**` or `**Cauchy-Schwarz inequality**`. The phrase is kept so that the generator
  can merge variants of one result into one star.
Registered instances and structure field projections are never candidates.

For every anchor it walks type references and definition/proof references through non-anchor
Mathlib declarations and stops at the first anchors it meets. Each hit becomes one edge
`source_anchor → anchor` with flag 1 when it was reached from the anchor's type and 2 when it was
only reached from the value. Each edge also records two measured quantities for its strength:
`hop`, the breadth-first layer at which the source was met (1 = named directly by the anchor), and
`support`, how many of the walked declarations (the anchor itself included) name the source directly.
Declarations outside `Mathlib.*` and `Archive.*` are matched but not expanded.

Lines `import Archive.X` at the top of the anchor file name Archive modules to import besides
`Mathlib`: a few famous theorems in docs/1000.yaml are proved there. Only `Mathlib.*` declarations
are discovered as candidates.
-/

namespace KnowledgeGalaxy.AnchorGraph

/-- Digits are numeric parts, as in the private name `_private.Mathlib.X.0.lemma`. -/
private def nameFromString (value : String) : Name :=
  value.splitOn "." |>.foldl (fun n part => match part.toNat? with
    | some k => Name.num n k
    | none => Name.str n part) Name.anonymous

private def kindOf : ConstantInfo → String
  | .axiomInfo _ => "axiom"
  | .defnInfo _ => "definition"
  | .thmInfo _ => "theorem"
  | .opaqueInfo _ => "opaque"
  | .quotInfo _ => "quotient"
  | .inductInfo v => if v.ctors.length == 1 && !v.isRec then "structure" else "inductive"
  | .ctorInfo _ => "constructor"
  | .recInfo _ => "recursor"

private def moduleOf (env : Environment) (name : Name) : String :=
  match env.getModuleIdxFor? name with
  | some index => env.header.moduleNames[index.toNat]!.toString
  | none => ""

private def toolPrefixes : List String :=
  ["Mathlib.Tactic", "Mathlib.Lean", "Mathlib.Util", "Mathlib.Testing", "Mathlib.Deprecated", "Mathlib.Meta"]

private def inMathlib (module : String) : Bool := module.startsWith "Mathlib."

/-- Declarations whose references are walked: mathlib and the Archive showcase proofs. -/
private def expandable (module : String) : Bool := inMathlib module || module.startsWith "Archive."

private def isToolModule (module : String) : Bool := toolPrefixes.any fun p => module.startsWith p

/-- Type and value references. A structure's fields live in its constructor's type, so those count
as part of what is needed to state it. -/
private def refsOf (env : Environment) (info : ConstantInfo) : Array Name × Array Name :=
  let valueRefs := match info.value? (allowOpaque := true) with
    | some value => value.getUsedConstants
    | none => #[]
  let ctorRefs := match info with
    | .inductInfo v => v.ctors.foldl (fun acc ctor =>
        acc ++ ((env.find? ctor).map (·.type.getUsedConstants) |>.getD #[])) #[]
    | _ => #[]
  (info.type.getUsedConstants ++ ctorRefs, valueRefs)

/-- Anchors reached from `seeds`, stopping at anchors and expanding only Mathlib and Archive declarations.
Each hit carries its breadth-first layer (`hop`) and how many walked declarations name it (`support`). -/
private def reach (env : Environment) (anchors : Std.HashSet Name) (self : Name) (seeds : Array Name)
    (limit : Nat) : Array (Name × Nat × Nat) × Bool := Id.run do
  let mut seen : Std.HashSet Name := ({} : Std.HashSet Name).insert self
  let mut support : Std.HashMap Name Nat := {}
  let mut queue := #[]
  let mut layer := #[]
  for seed in seeds do
    if anchors.contains seed && seed != self then
      support := support.insert seed 1
    unless seen.contains seed do
      seen := seen.insert seed
      queue := queue.push seed
      layer := layer.push 1
  let mut hits := #[]
  let mut cursor := 0
  let mut truncated := false
  while cursor < queue.size do
    let current := queue[cursor]!
    let hop := layer[cursor]!
    cursor := cursor + 1
    if anchors.contains current then
      hits := hits.push current
      continue
    if cursor > limit then
      truncated := true
      break
    unless expandable (moduleOf env current) do continue
    let some info := env.find? current | continue
    let (typeRefs, valueRefs) := refsOf env info
    let mut named : Std.HashSet Name := {}
    for next in typeRefs ++ valueRefs do
      if anchors.contains next && next != self && !named.contains next then
        named := named.insert next
        support := support.insert next (support.getD next 0 + 1)
      unless seen.contains next do
        seen := seen.insert next
        queue := queue.push next
        layer := layer.push (hop + 1)
  -- Layers of the hits, looked up after the walk so that support counts every naming declaration.
  let mut hopOf : Std.HashMap Name Nat := {}
  for i in [:queue.size] do
    hopOf := hopOf.insert queue[i]! layer[i]!
  return (hits.map fun h => (h, hopOf.getD h 1, support.getD h 1), truncated)

/-- Candidate origin of a declaration, or none. -/
private def candidateOrigin (env : Environment) (name : Name) (info : ConstantInfo) : Option String :=
  let last := name.components.getLast!.toString
  if last.startsWith "inst" || last.startsWith "_" || Meta.isInstanceCore env name then none else
  match info with
  | .thmInfo _ => some "theorem"
  | .inductInfo v => some (if v.ctors.length == 1 && !v.isRec then "structure" else "inductive")
  | .defnInfo d =>
    if env.isProjectionFn name then none else
    let body := d.type.getForallBody
    if body.isSort then some "definition" else some "function"
  | _ => none

/-- Words that mark a bold docstring phrase as the name of a result. -/
private def resultWords : List String :=
  ["theorem", "lemma", "inequality", "formula", "identity", "principle", "criterion", "law", "reciprocity",
   "conjecture", "rule", "trick", "duality", "correspondence", "integration by parts"]

/-- The bold name of a result in a docstring (`**Rolle's theorem**`), or none. -/
private def resultName (doc : String) : Option String :=
  match doc.splitOn "**" with
  | _ :: phrase :: _ :: _ =>
    let phrase := (phrase.replace "\n" " ").replace "\t" " "
    let lower := phrase.toLower
    if (lower.splitOn "alias").length > 1 then none
    else if resultWords.any (fun w => (lower.splitOn w).length > 1) then some phrase else none
  | _ => none

unsafe def extract (outputPath : System.FilePath) (anchorFile : System.FilePath) (minTypeUses minFunctionUses limit : Nat) :
    IO Unit := do
  let lines := (← IO.FS.lines anchorFile).filter (· ≠ "")
  let extra := lines.filter (fun l => l.startsWith "import ") |>.map fun l => nameFromString ((l.splitOn " ").filter (· ≠ "")).getLast!
  let env ← importModules (#[{ module := `Mathlib }] ++ extra.map fun m => { module := m }) {} 0 (loadExts := true)
  let requested := lines.filter (fun l => !l.startsWith "import ") |>.map nameFromString
  let missing := requested.filter (!env.contains ·)
  -- Structure-like candidates and how many Mathlib declarations mention them in their type.
  let mut candidates : Std.HashMap Name String := {}
  for (name, info) in env.constants.map₁.toList do
    if name.isInternal then continue
    let module := moduleOf env name
    if !inMathlib module || isToolModule module then continue
    if let some kind := candidateOrigin env name info then
      candidates := candidates.insert name kind
  let mut typeUses : Std.HashMap Name Nat := {}
  for (name, info) in env.constants.map₁.toList do
    unless inMathlib (moduleOf env name) do continue
    for used in info.type.getUsedConstants do
      if used != name && candidates.contains used then
        typeUses := typeUses.insert used (typeUses.getD used 0 + 1)
  let mut order : Array Name := requested.filter env.contains
  let mut origin : Std.HashMap Name String := {}
  for name in order do
    origin := origin.insert name "listed"
  let mut docs : Std.HashMap Name String := {}
  let mut named : Std.HashMap Name String := {}
  for (name, kind) in candidates.toArray.qsort (fun a b => Name.lt a.1 b.1) do
    let needed := if kind == "function" then minFunctionUses else if kind == "theorem" then 0 else minTypeUses
    if typeUses.getD name 0 < needed || origin.contains name then continue
    if let some doc ← findDocString? env name then
      if kind == "theorem" then
        let some phrase := resultName doc | continue
        named := named.insert name phrase
      docs := docs.insert name doc
      order := order.push name
      origin := origin.insert name kind
  for name in order do
    unless docs.contains name do
      if let some doc ← findDocString? env name then
        docs := docs.insert name doc
  let anchors : Std.HashSet Name := order.foldl (·.insert ·) {}
  let mut index : Std.HashMap Name Nat := {}
  for i in [:order.size] do
    index := index.insert order[i]! i
  let mut edges : Array Nat := #[]
  let mut truncated : Array String := #[]
  for i in [:order.size] do
    let name := order[i]!
    let some info := env.find? name | continue
    let (typeRefs, valueRefs) := refsOf env info
    let (typeHits, cutType) := reach env anchors name typeRefs limit
    let (allHits, cutAll) := reach env anchors name (typeRefs ++ valueRefs) limit
    if cutType || cutAll then truncated := truncated.push name.toString
    let typeSet : Std.HashSet Name := typeHits.foldl (fun s h => s.insert h.1) {}
    let allSet : Std.HashSet Name := allHits.foldl (fun s h => s.insert h.1) {}
    for (hit, hop, support) in allHits do
      edges := edges.push (index.getD hit 0) |>.push i |>.push (if typeSet.contains hit then 1 else 2)
        |>.push hop |>.push support
    for (hit, hop, support) in typeHits do
      unless allSet.contains hit do
        edges := edges.push (index.getD hit 0) |>.push i |>.push 1 |>.push hop |>.push support
  let rows := order.map fun name =>
    let kind := (env.find? name).map kindOf |>.getD "missing"
    let doc := docs.getD name ""
    Json.arr #[toJson name.toString, toJson (moduleOf env name), toJson kind, toJson (origin.getD name ""),
      toJson (typeUses.getD name 0), toJson doc, toJson (named.getD name "")]
  let payload := Json.mkObj [
    ("schema_version", toJson "knowledge-galaxy.lean-anchor-graph.2"),
    ("toolchain", toJson "leanprover/lean4:v4.36.0-rc2"),
    ("source_revisions", Json.mkObj [
      ("lean-core", toJson "b35cb10cf2ced51a2fd1880cfdbf75c71ab7a35a"),
      ("mathlib", toJson "9bb5e306206014ecee5f033738bb5a6a8490d5c9")]),
    ("min_type_uses", toJson minTypeUses),
    ("min_function_uses", toJson minFunctionUses),
    ("visit_limit", toJson limit),
    ("anchor_fields", toJson #["name", "module", "kind", "origin", "type_uses", "doc", "result_name"]),
    ("anchors", Json.arr rows),
    ("missing", toJson (missing.map toString)),
    ("truncated", toJson truncated),
    ("edge_encoding", toJson "flat quintuples: source_anchor, anchor, flag (1 reached from type, 2 only from value), hop, support"),
    ("edges", toJson edges)]
  if let some parent := outputPath.parent then
    IO.FS.createDirAll parent
  IO.FS.writeFile outputPath payload.compress
  IO.println s!"anchor graph: {order.size} anchors ({missing.size} missing), {edges.size / 5} edges, {truncated.size} truncated"

end KnowledgeGalaxy.AnchorGraph
