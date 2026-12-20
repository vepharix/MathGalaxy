import Lean

open Lean

/-!
Unfiltered degree table of the Mathlib declaration graph (research log, 2026.12.16).

One row per constant declared in a `Mathlib.*` module. An edge `A → B` means the type or value of `A`
mentions `B` (for an inductive type, its constructors' types count as its type). Nothing is filtered;
the flags only describe each row so that a later filter can be measured, not assumed.

Columns: name, kind, flags, outType, outAll, outMathlib, inType, inAll, bold.
* bold: the first `**bold**` phrase of the docstring, which is how mathlib names a result
  (`**Rolle's theorem**`); empty when there is none.
* outType / outAll: distinct constants in the type / in type and value, self excluded.
* outMathlib: the part of outAll declared in Mathlib.
* inType / inAll: Mathlib declarations that mention this one in their type / anywhere.
Flags: 1 compiler-internal or auxiliary name, 2 tool module (Mathlib.Tactic and similar),
4 has a docstring, 8 instance-like name, 16 structure projection, 32 registered instance,
64 definition whose value is a type or proposition, 128 definition whose value is a structure
(bundled map, instance-like construction), 256 class, 512 a proposition-valued definition or a structure, class or
inductive type that lives in Prop (a property such as `Nontrivial` or `IsSubnormal`).
-/

/-- First `**…**` phrase of a docstring, on one line. -/
private def boldPhrase (doc : String) : String :=
  match doc.splitOn "**" with
  | _ :: phrase :: _ :: _ => (phrase.replace "\t" " ").replace "\n" " "
  | _ => ""

private def kindOf : ConstantInfo → String
  | .axiomInfo _ => "axiom"
  | .defnInfo _ => "definition"
  | .thmInfo _ => "theorem"
  | .opaqueInfo _ => "definition"
  | .quotInfo _ => "quotient"
  | .inductInfo v => if v.ctors.length == 1 && !v.isRec then "structure" else "inductive"
  | .ctorInfo _ => "constructor"
  | .recInfo _ => "recursor"

private def toolPrefixes : List String :=
  ["Mathlib.Tactic", "Mathlib.Lean", "Mathlib.Util", "Mathlib.Testing", "Mathlib.Deprecated", "Mathlib.Meta"]

private def dedup (xs : Array Name) (self : Name) : Array Name := Id.run do
  let mut seen : Std.HashSet Name := {}
  let mut out := #[]
  for x in xs do
    if x != self && !seen.contains x then
      seen := seen.insert x
      out := out.push x
  return out

unsafe def main (args : List String) : IO UInt32 := do
  let [outputPath] := args | IO.eprintln "usage: DegreeStats OUTPUT_TSV"; return 2
  initSearchPath (← findSysroot)
  enableInitializersExecution
  let env ← importModules #[{ module := `Mathlib }] {} 0 (loadExts := true)
  let moduleOf := fun (n : Name) => match env.getModuleIdxFor? n with
    | some i => env.header.moduleNames[i.toNat]!.toString | none => ""
  let decls := env.constants.map₁.toArray.filter fun (n, _) => (moduleOf n).startsWith "Mathlib."
  IO.println s!"Mathlib declarations: {decls.size}"
  -- References are independent per declaration, so compute them in parallel chunks.
  let chunk := 4096
  let mut tasks : Array (Task (Array (Array Name × Array Name))) := #[]
  for start in [0:decls.size:chunk] do
    let part := decls.extract start (start + chunk)
    tasks := tasks.push <| Task.spawn fun _ => part.map fun ((name, info) : Name × ConstantInfo) =>
      let ctorRefs := match info with
        | .inductInfo v => v.ctors.foldl (fun acc c =>
            acc ++ ((env.find? c).map (fun (ci : ConstantInfo) => ci.type.getUsedConstants) |>.getD #[])) #[]
        | _ => #[]
      let typeRefs := dedup (info.type.getUsedConstants ++ ctorRefs) name
      let valueRefs := match info.value? (allowOpaque := true) with
        | some v => v.getUsedConstants | none => #[]
      (typeRefs, dedup (typeRefs ++ valueRefs) name)
  let refs := tasks.foldl (fun acc t => acc ++ t.get) #[]
  let mut inType : Std.HashMap Name Nat := {}
  let mut inAll : Std.HashMap Name Nat := {}
  for (typeRefs, allRefs) in refs do
    for r in typeRefs do inType := inType.insert r (inType.getD r 0 + 1)
    for r in allRefs do inAll := inAll.insert r (inAll.getD r 0 + 1)
  let h ← IO.FS.Handle.mk outputPath .write
  h.putStrLn "name\tkind\tflags\toutType\toutAll\toutMathlib\tinType\tinAll\tbold"
  for i in [:decls.size] do
    let (name, info) := decls[i]!
    let (typeRefs, allRefs) := refs[i]!
    let last := match name.components.getLast? with | some c => c.toString | none => ""
    let module := moduleOf name
    let internal := name.isInternal || isAuxRecursor env name || isNoConfusion env name
    let mut flags := 0
    if internal then flags := flags + 1
    if toolPrefixes.any (fun p => module.startsWith p) then flags := flags + 2
    let doc ← findDocString? env name
    if doc.isSome then flags := flags + 4
    if last.startsWith "inst" then flags := flags + 8
    if env.isProjectionFn name then flags := flags + 16
    if Meta.isInstanceCore env name then flags := flags + 32
    if let .defnInfo d := info then
      let body := d.type.getForallBody
      if body.isSort then flags := flags + 64
      else if let some (.inductInfo v) := body.getAppFn.constName? >>= env.find? then
        if v.ctors.length == 1 && !v.isRec then flags := flags + 128
    if isClass env name then flags := flags + 256
    if info.type.getForallBody.isProp then flags := flags + 512
    let outMathlib := (allRefs.filter fun r => (moduleOf r).startsWith "Mathlib.").size
    h.putStrLn s!"{name}\t{kindOf info}\t{flags}\t{typeRefs.size}\t{allRefs.size}\t{outMathlib}\t{inType.getD name 0}\t{inAll.getD name 0}\t{boldPhrase (doc.getD "")}"
  IO.println s!"wrote {outputPath}"
  return 0
