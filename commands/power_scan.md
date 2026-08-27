---
id: ota_power_scan
name: 功率扫描
command: sweep power {start} {stop} {step}
params:
  start:
    type: int
    default: 0
    desc: 起始功率
  stop:
    type: int
    default: 30
    desc: 结束功率
  step:
    type: int
    default: 5
    desc: 扫描步长
category: ota
risk: high
impact: Changes RF test conditions across a configured power range.
tags:
  - power
  - sweep
---

## 功能说明

执行功率扫描，用于快速验证射频链路。

