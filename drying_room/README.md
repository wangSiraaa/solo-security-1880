# 印务档库离线风干件保护（`drying_room`）

给印务档库做**离线风干件保护**的纯标准库数字模型。整个工况只用整数模拟
**清水**挥发，不操作任何现场药品；没有外部资源、网络调用或脚本执行。

## 溯源：只认真正锁版的画布

- 笔迹必须 `locked=True`、`hidden=False`，且其 `plate_revision` 等于当前
  已锁入字模版的修订哈希才会计入（`provenance.evaluate_sheet`）。
- **隐藏层**笔迹登记为 `hidden_layer`，**改后未曾锁入**的笔迹登记为
  `not_locked_into_plate`，两者都不参与挥发等级与安全间距核算。
- 一张纸的**挥发等级** = 锁版湿印按版主签样材质表的挥发贡献之和（整数）。
- **安全间距**按湿印格位的曼哈顿距离逐对核算，低于材质表约定即拒收。
- 旧阅样人可拿实际图纸调 `DryingOffice.revalidate(...)` 重新验证等级，
  结论只由锁版修订、画布笔迹与材质表决定，并可在班次账本中查本班真收纸面。

## 柜务：两种方式择其一

| 方式 | 风道 | 占位 | 记录 | 适用 |
| --- | --- | --- | --- | --- |
| `partition_tray` 带隔断整纸盘 | 每件独立风道 | 同区两个相邻隔层位 | 每件独立记录、搬动少 | 必须同时干燥才赶得上实约（tier3） |
| `open_stagger` 开放架错峰 | 共用区按拍排期 | 每件一个隔层位 | 排期避免相邻墨区同时挥发 | 受邻位限制但时间充足（tier2） |

- 同一换气区同一拍的危险墨位**挥发等级合算**，每区不得超过约定安全上限
  （默认 `zone_cap=3`）；任何一件另有单件上限（默认 `item_cap=3`）。
- 隔断盘找不到两个空闲邻位、或工时不足时，自动改评估开放架错峰；
  已有开场预约在两种方式下都被保留，纸面不会空等预约位。
- 未接通风道的换气区（`connected=False`）不承接任何湿印。

## 实测与签放：预约不能替代实测

- 每件必须累计达到**获准干燥量**（默认 3 拍）才能实移展示位；
  干燥量只来自 `DryEvidence` 实测凭据，预约不产生任何干燥量。
- 展示预约前移到约定干燥拍之前会得到 `display_before_dry_quota` 原因码，
  **不得提前出库**；最早可放行拍取“入柜拍 + 获准干燥量”与预约拍的较晚者。
- 专业台可用 `verify_display_custody(...)` 在展示前重查实际保管状态，
  凭据缺失或部分干燥一律拦截。

## 准入分级

- `tier1_ready`：风道、空位、工时都充足，本拍即可签，给出具体占用；
- `tier2_stagger`：受邻位限制但时间充足，给出错峰起止拍与隔层；
- `tier3_simultaneous`：必须同时干燥，走隔断整纸盘、独立风道、同拍起停；
- `rejected`：单件超台位上限、风道未连通、凭据不全，或预约想替代实测。

## 30 秒验收

```bash
cd /workspace
python3 -m drying_room selftest

# 查看题面任一情形的完整裁决（文本或 JSON）
python3 -m drying_room case case_a
python3 -m drying_room case case_b --format json

# 与字模包一起跑全部单元测试
python3 -m unittest discover -s tests -v
```

## 题面情形对照

| 情形 | 数据构造 | 裁决 |
| --- | --- | --- |
| A 两件各一处等级二湿印 | `scenarios.case_a` | 可交，tier1，两条独立风道各放一只隔断盘 |
| B 乙重新锁版新增两印记、单件等级四 | `scenarios.case_b` | 拒收，`item_cap_exceeded:纸乙`（4 > 3） |
| C 乙展示预约前移到干燥拍之前 | `scenarios.case_c` | 拒收，`display_before_dry_quota:纸乙`，不得提前出库 |
| D 风道不连通 + 部分干燥凭据遗漏 | `scenarios.case_d` | 拒收，`unconnected_duct` 与 `evidence_incomplete` |
| E 必须同时干燥才赶得上实约 | `scenarios.case_e_simultaneous` | tier3，两只隔断盘同拍起停、独立记录 |
| F 隔盘工时不足但时间充足 | `scenarios.case_f_stagger_only` | tier2，开放架错峰，相邻墨区拍位不重叠 |

## Python API 摘要

```python
from drying_room import DryingOffice, LockedPlate, Mark
from drying_room.cabinet import Cabinet, Slot, VentilationZone
from drying_room.ledger import DryEvidence
from drying_room.scenarios import build_materials, case_a

materials = build_materials()
office, request, evidence = case_a(materials)
ruling = office.admit_batch(request, evidence)

print(ruling.admitted, ruling.tier, ruling.mode)
print(office.shift_sheets("shift-1"))          # 旧阅样人查本班真收纸面
print(office.revalidate("纸甲", request.intakes[0].plate,
                        request.intakes[0].marks).volatility_level)
```
