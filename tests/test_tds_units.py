"""Unit tests for the TDS parser.

Builds a small probe program with dcc32 -VT (debug info in .tds)
and checks names, globals, procedures and locals decoding.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from delphi_mcp_server.tds import TdsFile

DCC32 = Path(
    r"C:\Program Files (x86)\Embarcadero\Studio\20.0\bin\dcc32.exe"
)

PROBE_SRC = r"""
program ProbeTdsTest;

{$APPTYPE CONSOLE}

type
  TZZMode = (zzmNone, zzmRun, zzmStop);

  TZZRec = record
    ZZRecInt: Integer;
    ZZRecPtr: Pointer;
  end;

  TZZClass = class
    ZZFieldInt: Integer;
    ZZFieldStr: string;
    class var ZZClassVar: Integer;
    procedure ZZMethod(AZZParam: Integer; AZZStr: string);
  end;

var
  ZZGlobalInt: Integer;
  ZZGlobalStr: string;
  ZZGlobalObj: TZZClass;
  ZZGlobalRec: TZZRec;
  ZZGlobalEnum: TZZMode;

procedure TZZClass.ZZMethod(AZZParam: Integer; AZZStr: string);
var
  ZZLocalInt: Integer;
  ZZLocalPtr: Pointer;
begin
  ZZLocalInt := AZZParam + ZZFieldInt;
  ZZLocalPtr := Self;
  ZZGlobalInt := ZZLocalInt + Length(AZZStr);
  if ZZGlobalObj = Self then
    ZZGlobalInt := ZZGlobalInt + Ord(ZZGlobalEnum);
  if ZZLocalPtr = nil then
    ZZGlobalInt := -1;
end;

{$O-}
procedure QQProc5(AQ1, AQ2, AQ3, AQ4, AQ5: Integer);
var
  QL1: Integer;
  QL2: Pointer;
begin
  QL1 := AQ1 + AQ4 + AQ5;
  QL2 := nil;
  ZZGlobalInt := QL1 + AQ2 + AQ3;
  if QL2 = nil then
    ZZGlobalInt := -1;
end;

begin
  ZZGlobalInt := 42;
  ZZGlobalStr := 'probe';
  ZZGlobalObj := TZZClass.Create;
  ZZGlobalObj.ZZFieldInt := ZZGlobalInt;
  ZZGlobalObj.ZZMethod(ZZGlobalInt, ZZGlobalStr);
  ZZGlobalRec.ZZRecInt := 7;
  QQProc5(1, 2, 3, 4, 5);
end.
"""


@pytest.fixture(scope="module")
def tds(tmp_path_factory):
    if not DCC32.exists():
        pytest.skip("dcc32 not found")
    work = tmp_path_factory.mktemp("tdsprobe")
    src = work / "ProbeTdsTest.dpr"
    src.write_text(PROBE_SRC, encoding="utf-8")
    proc = subprocess.run(
        [str(DCC32), "-$D+", "-GD", "-M", "-VT", str(src)],
        cwd=work, capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    tds_path = work / "ProbeTdsTest.tds"
    assert tds_path.exists()
    return TdsFile.parse(tds_path.read_bytes())


def test_names_blob(tds):
    assert len(tds.names) > 100
    assert "_ZZGlobalInt" in tds.names
    assert "AZZParam" in tds.names
    assert "ZZFieldInt" in tds.names


def test_globals(tds):
    found = {s.name: s for s in tds.globals_named("ZZGlobal")}
    assert set(found) == {
        "_ZZGlobalInt", "_ZZGlobalStr", "_ZZGlobalObj",
        "_ZZGlobalRec", "_ZZGlobalEnum",
    }
    for sym in found.values():
        assert sym.kind == "global"
        assert sym.seg == 4  # .bss segment in this probe
        assert sym.offset > 0
    # Declaration order in .bss: Int, Str, Obj, Rec, Enum.
    offs = [found[n].offset for n in (
        "_ZZGlobalInt", "_ZZGlobalStr", "_ZZGlobalObj",
        "_ZZGlobalRec", "_ZZGlobalEnum")]
    assert offs == sorted(offs)


def test_method_vars(tds):
    for stream in tds.streams:
        for sym in stream:
            if sym.kind == "proc" and "ZZMethod" in sym.name:
                vars_ = {v.name: v for v in tds.proc_vars(stream, sym)}
                assert "Self" in vars_
                assert vars_["AZZStr"].kind == "stackvar"
                assert vars_["AZZStr"].ebp_offset == -4
                assert vars_["AZZParam"].kind == "regvar"
                assert vars_["ZZLocalInt"].kind == "regvar"
                # Register codes from trailing scope records:
                # Self is always EBX (20) in register convention.
                assert vars_["Self"].reg_code == 20
                assert vars_["AZZParam"].reg_code != 0
                assert vars_["ZZLocalInt"].reg_code != 0
                return
    raise AssertionError("ZZMethod proc record not found")


def test_stack_params(tds):
    for stream in tds.streams:
        for sym in stream:
            if sym.kind == "proc" and "QQProc5" in sym.name:
                vars_ = {v.name: v for v in tds.proc_vars(stream, sym)}
                assert vars_["AQ4"].ebp_offset == 12  # first stack param
                assert vars_["AQ5"].ebp_offset == 8   # second stack param
                assert vars_["QL1"].ebp_offset < 0
                assert vars_["QL2"].ebp_offset < vars_["QL1"].ebp_offset
                return
    raise AssertionError("QQProc5 proc record not found")


def test_record_type_offsets(tds):
    trec = tds.types_by_name.get("TZZRec")
    assert trec is not None
    members = {m.name: m for m in trec.members}
    assert members["ZZRecInt"].offset == 0
    assert members["ZZRecPtr"].offset == 4


def test_proc_at(tds):
    for stream in tds.streams:
        for sym in stream:
            if sym.kind == "proc" and "ZZMethod" in sym.name:
                hit = tds.proc_at(stream, sym.seg, sym.offset + 3)
                assert hit is sym
                return
    raise AssertionError("ZZMethod proc record not found")


def test_types(tds):
    tclass = tds.types_by_name.get("TZZClass")
    assert tclass is not None
    members = {m.name: m for m in tclass.members}
    assert members["ZZFieldInt"].offset == 0
    assert members["ZZFieldStr"].offset == 4
    # Variable typeIdx linkage (aliases self/self-1/self-2).
    obj_var = tds.globals_named("ZZGlobalObj")[0]
    assert tds.type_for_idx(obj_var.type_idx) is tclass


def test_tds_variables_e2e(tmp_path):
    """Live debug stop: locals/params/globals by name from .tds."""
    if not DCC32.exists():
        pytest.skip("dcc32 not found")
    from delphi_mcp_server.debugger import Win32Debugger

    src = tmp_path / "ProbeTdsTest.dpr"
    src.write_text(PROBE_SRC, encoding="utf-8")
    proc = subprocess.run(
        [str(DCC32), "-$D+", "-GD", "-M", "-VT", str(src)],
        cwd=tmp_path, capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    exe = tmp_path / "ProbeTdsTest.exe"
    assert exe.exists()

    line_no = next(
        i for i, l in enumerate(PROBE_SRC.splitlines(), start=1)
        if "ZZGlobalInt := QL1 + AQ2 + AQ3" in l
    )
    method_line = next(
        i for i, l in enumerate(PROBE_SRC.splitlines(), start=1)
        if "ZZGlobalInt := ZZLocalInt + Length(AZZStr)" in l
    )

    eng = Win32Debugger()
    try:
        launched = eng.launch(str(exe))
        assert launched["state"] == "stopped"
        assert eng.tds is not None
        bp_m = eng.set_breakpoint(file="ProbeTdsTest.dpr", line=method_line)
        assert "error" not in bp_m and bp_m["enabled"]
        bp = eng.set_breakpoint(file="ProbeTdsTest.dpr", line=line_no)
        assert "error" not in bp and bp["enabled"]

        # First stop: inside ZZMethod (register variables).
        stop_m = eng.continue_run("continue", 30.0)
        assert stop_m["reason"] == "breakpoint"
        assert "ZZMethod" in (stop_m.get("symbol") or "")
        mvars = {v["name"]: v for v in eng.variables()["variables"]}
        regs = eng.registers(eng.current_tid)
        assert int(mvars["Self"]["value"], 16) == regs["ebx"]
        assert int(mvars["AZZParam"]["value"], 16) == 42
        assert int(mvars["ZZLocalInt"]["value"], 16) == 84

        # Line stepping lands on a different source line.
        stepped = eng.step_line()
        assert stepped["reason"] == "step_into", stepped
        assert stepped.get("line") != stop_m.get("line"), stepped

        stop = eng.continue_run("continue", 30.0)
        assert stop["reason"] == "breakpoint"
        tid = eng.current_tid

        variables = {v["name"]: v for v in eng.variables()["variables"]}
        # QL1 = AQ1 + AQ4 + AQ5 = 1 + 4 + 5 (already assigned)
        assert variables["QL1"]["kind"] == "stackvar"
        assert int(variables["QL1"]["value"], 16) == 10
        assert int(variables["AQ4"]["value"], 16) == 4   # stack param
        assert int(variables["AQ5"]["value"], 16) == 5   # stack param
        assert variables["QL2"]["value"] is not None     # pointer slot

        # Eval by variable name (locals and globals).
        assert eng._evaluate("QL1", tid) == 10
        assert eng._evaluate("QL1 + AQ4", tid) == 14
        # ZZMethod ran before: ZZGlobalInt = (42 + 42) + Length('probe') = 89.
        assert eng._evaluate("ZZGlobalInt", tid) == 89

        globs = {g["name"]: g for g in eng.globals_list("ZZGlobal")}
        assert int(globs["_ZZGlobalInt"]["value"], 16) == 89
        assert globs["_ZZGlobalInt"]["address"] is not None
        # String globals decode to text, not a pointer.
        assert globs["_ZZGlobalStr"]["value"] == "probe"

        # Dotted field access through TDS type info: main set
        # ZZGlobalObj.ZZFieldInt := 42 before calling QQProc5.
        assert eng._evaluate("ZZGlobalObj.ZZFieldInt", tid) == 42
        fields = eng.fields("ZZGlobalObj")
        fmap = {f["name"]: f for f in fields["fields"]}
        assert "ZZFieldInt" in fmap
        assert int(fmap["ZZFieldInt"]["value"], 16) == 42
        # Unset string field decodes to empty text.
        assert fmap["ZZFieldStr"]["value"] == ""
        # Record global: fields addressed directly (no VMT slot).
        assert eng._evaluate("ZZGlobalRec.ZZRecInt", tid) == 7
    finally:
        try:
            eng.detach()
        except Exception:
            pass
