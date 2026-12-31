"""Guarded in-memory Frida hooks for the 13-issue offline repairs.

Only applies to the WeGame 2026-12-29 DX12 client build
(`2ef090346a0a61c90a404449c56caa39aef59fabd4a4f27e3df7dfa3ca32355f`).
Every hook waits for the decrypted machine-code signature before attaching;
no executable bytes are modified on disk.

Frida 17 compatibility: NativePointer / Int64 use `.toInt32()` (not `.toInt()`);
only `onLeave` ReturnValue supports `.replace()`.
"""
import json

WEGAME_20261229_EXE = '2ef090346a0a61c90a404449c56caa39aef59fabd4a4f27e3df7dfa3ca32355f'

SIGNATURES = {
    '0x3b4d6b0': '56574883ec2889d789ce488b0d879eb103e89a80',   # IdentityStageRow lookup
    '0x3354e00': '4157415641554154565755534883ec484889ce48',   # Xinfa Lua list builder
    '0x33390f0': '415741565657534883ec304889ce488db9b00000',   # Xinfa (mPos, id) pair rebuild
    '0x335c6c0': '564883ec5080b9fc0100000074344889c88d0cd5',   # Old Xinfa_AddQianXiu sender (0x45a5)
    '0x3334930': '564883ec5080b9fc0100000074110fb789000200',   # New Xinfa 0x4556 sender
}


def build_hook(exe_sha: str = WEGAME_20261229_EXE):
    if (exe_sha or '').lower() != WEGAME_20261229_EXE:
        raise RuntimeError('fix13 client hooks require WeGame 2026-12-29 build ' + WEGAME_20261229_EXE)
    source = r'''(() => {
const SIGS = __SIGS__;
const base = Process.getModuleByName('WuXia_Client_dx12.exe').base;
const at = va => base.add(va - 0x400000);
const hex = s => Uint8Array.from(s.match(/../g), v => parseInt(v, 16));
const equal = (p, s) => {
  try {
    const a = new Uint8Array(p.readByteArray(s.length / 2));
    const b = hex(s);
    for (let i = 0; i < b.length; i++) if (a[i] !== b[i]) return false;
    return true;
  } catch (e) { return false; }
};

// #5 小师妹：服务端已下发菜单 2030002500（迎接新来的师妹），但客户端本地按
// NpcFuncTreeCfgTable 该行的 cond_idx_lst=[1000,0,1001,0,0] 过滤（条件1000=任务35155）。
// 只将该行 cond_idx_lst 中的 1000 与 1001 两个索引清零（其余菜单完全不动）。
let adoptPatched = false, adoptScanning = false, adoptTries = 0;
const adoptPattern = 'e8 03 00 00 00 00 00 00 e9 03 00 00 00 00 00 00 00 00 00 00';
function clearAdoptMenuCond() {
  if (adoptPatched || adoptScanning) return;
  if (++adoptTries > 120) return;
  adoptScanning = true;
  let ranges = [];
  try { ranges = Process.enumerateRanges({ protection: 'rw-', coalesce: true }); }
  catch (e) { adoptScanning = false; setTimeout(clearAdoptMenuCond, 2000); return; }
  let finished = 0;
  const doneOne = () => {
    if (++finished >= ranges.length) {
      adoptScanning = false;
      if (!adoptPatched) setTimeout(clearAdoptMenuCond, 2000);
    }
  };
  for (const r of ranges) {
    if (r.size > 256 * 1024 * 1024) { doneOne(); continue; }
    try {
      Memory.scan(r.base, r.size, adoptPattern, {
        onMatch(address) {
          if (adoptPatched) return 'stop';
          try {
            const rowId = address.sub(0xa4).readU32();
            if (rowId === 2030002500) {
              const before = [address.readU32(), address.add(4).readU32(), address.add(8).readU32()];
              address.writeU32(0);
              address.add(8).writeU32(0);
              adoptPatched = true;
              send({ kind: 'fix13_adopt_menu_cond_cleared', address: address.toString(), before, rowId });
              return 'stop';
            }
          } catch (e) {}
        },
        onComplete() { doneOne(); },
        onError() { doneOne(); }
      });
    } catch (e) { doneOne(); }
  }
}
setTimeout(clearAdoptMenuCond, 1500);

// 心法槽位参悟上限：客户端本地 bMax = (curEfficiency >= maxEfficiency)，而 maxEfficiency 读取
// AcupointGlobalTable 行的 5 个 int (+0x00..+0x10)。将其定点修正为 (100,90,70,50,30)，
// 客户端到 90/70/50/30 时会自动触发原版提示“属性已达上限”并本地拦截参悟按钮。
let slotMaxDone = false, slotMaxTries = 0, slotReportCount = 0;
function patchSlotMax() {
  if (slotMaxDone && slotReportCount >= 4) return;
  if (++slotMaxTries > 120) return;
  try {
    const tmg = at(0x7667548).readPointer();
    if (tmg.isNull()) { setTimeout(patchSlotMax, 2000); return; }
    const gtObj = tmg.add(0x588).readPointer();
    if (gtObj.isNull()) { setTimeout(patchSlotMax, 2000); return; }
    const row = gtObj.add(0x20).readPointer();
    if (row.isNull()) { setTimeout(patchSlotMax, 2000); return; }
    const readMax = () => [0, 4, 8, 12, 16].map(o => row.add(o).readS32());
    const maxsBefore = readMax();
    const baseFloats = [0x14, 0x18, 0x1c, 0x20, 0x24].map(o => Number(row.add(o).readFloat().toFixed(6)));
    const want = [100, 90, 70, 50, 30];
    for (let i = 0; i < 5; i++) row.add(i * 4).writeS32(want[i]);
    slotMaxDone = true;
    const maxsAfter = readMax();
    const xmgr = at(0x76d3360).readPointer();
    const growths = [];
    try {
      const vb = xmgr.add(0x68).readPointer(), ve = xmgr.add(0x70).readPointer();
      for (let p = vb; p < ve && growths.length < 5; p = p.add(4)) growths.push(p.readS32());
    } catch (e) {}
    while (growths.length < 5) growths.push(0);
    const effInts = [], basesPct = [];
    try {
      const slotEff = new NativeFunction(at(0xd16830), 'float', ['pointer', 'int']);
      for (let s = 0; s < 5; s++) {
        const ef = slotEff(xmgr, s);
        effInts.push(Math.floor(ef * 100 + 0.5));
        basesPct.push(Math.round((ef - growths[s] / 100.0) * 100));
      }
    } catch (e) {
      for (let s = 0; s < 5; s++) { effInts.push(-1); basesPct.push(0); }
    }
    slotReportCount++;
    send({ kind: 'fix13_slot_max_patched', maxsBefore, maxsAfter, baseFloats, growths, effInts, basesPct });
    if (slotReportCount < 4) setTimeout(patchSlotMax, 5000);
  } catch (e) {
    setTimeout(patchSlotMax, 2000);
  }
}
setTimeout(patchSlotMax, 3000);

let attempts = 0;
function arm() {
  for (const k of Object.keys(SIGS)) {
    if (!equal(at(parseInt(k)), SIGS[k])) {
      if (++attempts < 900) { setTimeout(arm, 100); return; }
      send({ kind: 'fix13_hook_signature_failed', va: k });
      return;
    }
  }
  try {
    // #3 身份：市井(5) 没有 IdentityLevelTable 阶段行，本地查询返回 0 会阻断后续身份解锁。
    Interceptor.attach(at(0x3b4d6b0), {
      onLeave(retval) {
        try {
          const id = this.args[0].toInt32(), mode = this.args[1].toInt32();
          if (id === 5 && mode === 2 && retval.toInt32() === 0) {
            retval.replace(ptr(1));
            send({ kind: 'fix13_identity_shijing_allowed', id, mode });
          }
        } catch (e) { send({ kind: 'fix13_identity_hook_error', error: String(e) }); }
      }
    });

    // #7a 心法潜修：Lua 列表缓存 +0xd8 来自 +0xb0 的 (mPos, xinfa_id) 对；
    // 进入 Lua 列表构建前调用原生重建函数，保证 mPos 对应真实背包位置。
    const rebuildPairs = new NativeFunction(at(0x33390f0), 'void', ['pointer']);
    let pairLog = 0;
    Interceptor.attach(at(0x3354e00), {
      onEnter() {
        try {
          const mgr = this.context.rcx;
          rebuildPairs(mgr);
          if (pairLog < 3) {
            const b0 = mgr.add(0xb0), e0 = mgr.add(0xb8);
            const n = Math.min(99, Math.floor(e0.sub(b0).toInt32() / 8));
            const pairs = [];
            for (let i = 0; i < n; i++) {
              const p = b0.add(i * 8);
              pairs.push([p.readU16(), p.add(4).readU32()]);
            }
            send({ kind: 'fix13_xinfa_pairs_rebuilt', count: n, bag_count: mgr.add(0x8f8).readU32(), pairs });
            pairLog++;
          }
        } catch (e) {
          send({ kind: 'fix13_xinfa_rebuild_error', error: String(e) });
        }
      }
    });
    let qxLog = 0;
    Interceptor.attach(at(0x335c6c0), {
      onEnter() {
        try {
          const pos = this.context.rcx.add(0x200).readU16();
          const axis = this.context.rdx.toInt32();
          if (qxLog < 20) { send({ kind: 'fix13_xinfa_qianxiu_request', proto: '0x45a5', pos, axis }); qxLog++; }
        } catch (e) {}
      }
    });
    let nqxLog = 0;
    Interceptor.attach(at(0x3334930), {
      onEnter() {
        try {
          const mgr = this.context.rcx;
          const valid = mgr.add(0x1fc).readU8();
          const pos = mgr.add(0x200).readU16();
          const arg = this.context.rdx.toInt32();
          if (nqxLog < 20) {
            send({ kind: 'fix13_xinfa_qianxiu_request', proto: '0x4556', valid, pos, axis: arg & 0xff });
            nqxLog++;
          }
        } catch (e) {}
      }
    });

    send({ kind: 'fix13_client_hooks_ready', build: 'wegame_20261229' });
  } catch (e) {
    send({ kind: 'fix13_client_hooks_failed', error: String(e) });
  }
}
setTimeout(arm, 500);
})();'''
    return source.replace('__SIGS__', json.dumps(SIGNATURES, separators=(',', ':')))
