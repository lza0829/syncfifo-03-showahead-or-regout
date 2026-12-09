# 纹深（syncfifo）

同步队列器件观测台：波形仿真通过 ∧ 综合无锁存器 ∧ 读写对拍与满空灯位一致 ∧ 弹窗收字窗权可核。

## 弹窗收字窗权（本题核心口径）

非空时弹出请求拉起，读口有两种节拍，收字权威窗由 `harness/policies/<档>/policy.json` 单一声明：

- `read_showahead`（**当拍窗**，出厂默认 `sync_fifo`，`READ_REG=0`）：弹出请求当拍读口就等于当时队首，对拍只认 `req_same` / `pop_req` 窗。
- `read_regout`（**下一拍窗**，`sync_fifo_regout` 或 `sync_fifo READ_REG=1`）：当拍读口仍是输出寄存器旧值（首弹为复位字面 `0x00`），不得入账；对拍必须等弹出沿后 `post1` / `pop_post` 的稳定值。

`tb/tb_pop_window.v` 在**同一弹出沿**上驱动两档，沿前后各多采数拍（`PW_CYC` 轨迹 + `data/runs/pop_window.vcd`）：

- 同沿当拍读口字字面相反：showahead=`0xff`、regout=`0x00`（异或 `0xff`）；
- 错窗对拍必失败：同拍规则套 regout 采到 `00`、下拍规则套 showahead 采到 `a5`，连续弹出还会整段移位（夹具内 `PW_TRAP` 与 `harness/window_gate.py` 双重复核）；
- 窗权威翻面后重放同一沿，对拍首字换窗（`ff→a5`，见报告 `flip`）；
- 甲队列 `jia`（showahead，`10..17`）改弹窗纪律只改自己的窗；乙队列 `yi`（regout，`e0..e7`）出队字与签名翻面前后不变；
- 沿前后回看 `level/empty/full/af/ae` 灯位，排空后 `level=0 empty=1`；
- 波形节选解释与读写对拍页的对外首字同源于 `data/runs/window_report.json`（默认权威首字 `0xff`）。

范围边界：空队同拍直通、半字拼装、同址读写冲突均不进入窗权夹具；非空稳态下其余读写对错关系沿用原六场景口径。

## 目录

- `rtl/` 器件与参数头（存储体、指针、灯位、顶层、`READ_REG` 双档读出）
- `tb/` 主激励 + 水位刻度激励 + 弹窗窗权夹具
- `scripts/` 仿真 / 窗权 / 综合 / 刻度脚本
- `harness/` 合取门禁、日志解析、窗权策略与门禁
- `harness/policies/read_showahead/`、`harness/policies/read_regout/` 两档窗权政策
- `backend/` 控制面（只回摘要字段）
- `frontend/` 中文观测页（含「窗权对照」页）
- `data/fixtures/` 水位真值与用例名
- `data/runs/` 运行日志、VCD、`window_report.json` 与队列字产物（挂载卷）

## 一键门禁

```bash
sh scripts/run_sim.sh      # 主对拍 + 水位刻度 + 窗权夹具/窗权门禁
sh scripts/run_window.sh   # 只跑窗权夹具与 window_gate
sh scripts/run_synth.sh   # 两个顶层都综合，扫描锁存器
```

## 起栈

```bash
docker compose up -d --build
```

- 观测页 http://127.0.0.1:9800 （导航：器件一览 · 波形节选 · 窗权对照 · 读写对拍 · 满空灯位 · 水位刻度 · 综合体检 · 合取总评 · 对照说明）
- 控制面 http://127.0.0.1:14800/api/health
- 窗权接口：`GET /api/window`（读报告）、`POST /api/window`（重跑窗权夹具）
