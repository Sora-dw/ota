---
id: ota_set_frequency
name: 设置载频
command: set frequency {frequency} MHz
params:
  frequency:
    type: int
    default: 3500
    desc: 目标频率，单位 MHz
category: ota
risk: high
impact: Changes the configured carrier frequency.
tags:
  - frequency
  - tuning
---

## 功能说明

设置 OTA 目标载频。

## 参数说明

- `frequency`：目标频率，单位 MHz

