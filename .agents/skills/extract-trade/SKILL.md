---
name: extract-trade
description: 从图片里面提取股票交易记录
---

<!-- Tip: Use /create-skill in chat to generate content with agent assistance -->

用户给定如下信息：
- 账户编号：用户指定的账户编号，例如 1、2 等
- 股票代码：用户指定的股票代码，例如 000001、000002 等

从用户上传的一张或多张股票APP截图图片里面，按照如下格式提取股票交易记录（截图里面的记录有可能是重复的）：

```
trade_date, symbol, side(buy/sell), quantity, price
2026-11-29, 000001, buy, 100, 10.5
2026-11-29, 000001, sell, 50, 20.3
```

保存到 CSV 文件中（系统临时文件夹），文件名可以根据股票代码名称生成，例如 `{{股票代码}}_{{日期}}.csv`。

然后调用交易记录插入脚本，将 CSV 文件中的记录插入到数据库中：

- 不用检查现有数据库中是否存在待导入的数据，我已经手工确保
- scripts/insert_trade_records.py 会从repo根目录的 .env.prod 文件中读取数据库连接配置。
- python使用当前uv创建的repo根目录的 .venv 环境运行，例如：

```
source .venv/bin/activate
python scripts/insert_trade_records.py --file {{股票代码}}_{{日期}}.csv --account-id {{账户编号}}
```