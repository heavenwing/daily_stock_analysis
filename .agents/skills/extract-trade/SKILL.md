---
name: extract-trade
description: 从用户上传的截图里面提取交易数据生成对应的INSERT SQL语句
---

# 执行过程

从用户上传的一张或多张截图中提取交易数据，生成portfolio_trades的INSERT SQL语句

- portfolio_trades的数据结构为：

  ```sql
  CREATE TABLE IF NOT EXISTS dsa.portfolio_trades
  (
      id integer NOT NULL DEFAULT nextval('portfolio_trades_id_seq'::regclass),
      account_id integer NOT NULL,
      trade_uid character varying(128) COLLATE pg_catalog."default",
      symbol character varying(16) COLLATE pg_catalog."default" NOT NULL,
      market character varying(8) COLLATE pg_catalog."default" NOT NULL,
      currency character varying(8) COLLATE pg_catalog."default" NOT NULL,
      trade_date date NOT NULL,
      side character varying(8) COLLATE pg_catalog."default" NOT NULL,
      quantity double precision NOT NULL,
      price double precision NOT NULL,
      fee double precision,
      tax double precision,
      note character varying(255) COLLATE pg_catalog."default",
      dedup_hash character varying(64) COLLATE pg_catalog."default",
      created_at timestamp without time zone,
      CONSTRAINT portfolio_trades_pkey PRIMARY KEY (id),
      CONSTRAINT uix_portfolio_trade_dedup_hash UNIQUE (account_id, dedup_hash),
      CONSTRAINT uix_portfolio_trade_uid UNIQUE (account_id, trade_uid),
      CONSTRAINT portfolio_trades_account_id_fkey FOREIGN KEY (account_id)
          REFERENCES dsa.portfolio_accounts (id) MATCH SIMPLE
          ON UPDATE NO ACTION
          ON DELETE NO ACTION
  )
  ```

- portfolio_accounts的数据为：

  ```csv
  id,market,currency
  1,cn,CNY
  2,hk,HKD
  ```

- 用户会提供账户id，通过account_id，得到market，currency字段
- 用户也可能会提供股票代码，通过股票代码可以得到symbol字段
- 如果用户没有提供股票代码，那么通过截图提取股票代码
- side字段是小写的buy/sell
- fee和tax字段如果没有提供，默认设置为0
- created_at字段为当前时间CURRENT_TIMESTAMP
- INSERT SQL语句是PostgreSQL格式的
- 生成SQL语句的时候，不用理解当前工作区的代码，仅根据上面的信息生成SQL语句
- 仅生成SQL语句，我会手动执行