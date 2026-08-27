---
id: sleep
name: 延时执行
command: sleep {seconds}
params:
  seconds:
    type: int
    default: 2
    desc: 延时秒数
risk: medium
impact: Delays the current test workflow.
---

## 功能说明

让远程服务器阻塞指定秒数。

## 参数说明

- **seconds**  
  延时的秒数，必须是整数。

## 示例

```bash
sleep 5
