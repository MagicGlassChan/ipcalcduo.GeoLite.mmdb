# ipcalcduo.GeoLite.mmdb

[中文](#中文) | [English](#english)

---

## 中文

为 **IPCalcDuo** 提供中文优先的 GeoLite 精简数据包。GitHub Actions 自动获取上游数据、完成生成与校验，并通过滚动 Release 发布。

本仓库是非官方转换项目，不代表 MaxMind 或 P3TERX。

### 更新规则

- 数据来源：[P3TERX/GeoLite.mmdb](https://github.com/P3TERX/GeoLite.mmdb) 的 `download` 分支。
- 更新周期：每周二 **03:33 UTC**（北京时间 **11:33**）。
- 每次下载固定到具体的上游提交，并校验 Git blob SHA-1。
- 上游 MMDB 没有变化时跳过发布。
- 滚动 Release 保留当前版本及最近两个历史版本，共 **3 个版本**。
- 原始 MMDB 和生成的数据包不提交到 Git 历史。
- 无需配置 `MAXMIND_ACCOUNT_ID` 或 `MAXMIND_LICENSE_KEY`。

### 数据内容

数据包包含 IPv4 国家、ASN、中国省市及中文字典等 8 个文件，不包含 OUI 厂商库。

发布前使用 **3000 个随机 IPv4 地址＋7 个固定边界样本**与原数据库对照；校验失败则不发布。

### 客户端使用

固定清单地址：

```text
https://github.com/MagicGlassChan/ipcalcduo.GeoLite.mmdb/releases/download/data-latest/manifest.json
```

客户端读取清单后，根据 `package.url` 下载数据包，并使用 `package.sha256` 校验。还应检查 `schemaVersion`、文件清单及上游构建时间；校验成功后再替换本地数据，失败时继续使用已有离线数据。


### 来源与许可

This product includes GeoLite Data created by MaxMind, available from <https://www.maxmind.com>.

- GeoLite EULA：<https://www.maxmind.com/en/geolite/eula>
- CC BY-SA 4.0：<https://creativecommons.org/licenses/by-sa/4.0/>
- 上游分发：<https://github.com/P3TERX/GeoLite.mmdb>

数据经过 IPv4 化和精简转换，中文名称优先。使用或再分发数据时，请同时遵守上游适用条款。

---

## English

This repository provides compact, Chinese-preferred GeoLite data packages for **IPCalcDuo**. GitHub Actions downloads upstream data, builds and verifies the package, and publishes it through a rolling Release.

This is an unofficial conversion project and is not affiliated with MaxMind or P3TERX.

### Update policy

- Upstream: the `download` branch of [P3TERX/GeoLite.mmdb](https://github.com/P3TERX/GeoLite.mmdb).
- Schedule: every Tuesday at **03:33 UTC** (**11:33 UTC+8**).
- Each run pins downloads to a specific upstream commit and verifies their Git blob SHA-1 values.
- Publication is skipped when the upstream MMDB content is unchanged.
- The rolling Release retains the current version plus two recent historical versions: **3 versions in total**.
- Neither the original MMDB files nor generated packages are committed to Git history.
- No `MAXMIND_ACCOUNT_ID` or `MAXMIND_LICENSE_KEY` is required.

### Data contents

Each package contains eight files for IPv4 country, ASN, China province/city and Chinese dictionary data. OUI vendor data is not included.

Before publication, **3,000 random IPv4 addresses plus 7 fixed boundary samples** are compared against the original databases. Any verification failure stops publication.

### Client usage

Stable manifest URL:

```text
https://github.com/MagicGlassChan/ipcalcduo.GeoLite.mmdb/releases/download/data-latest/manifest.json
```

Clients should download the package from `package.url` and verify it with `package.sha256`. They should also check `schemaVersion`, the file list and upstream build times. Replace local data only after all checks pass; otherwise, continue using the existing offline data.

### First publication

Arrange the files as follows so that GitHub can discover the workflow:

```text
.github/
├── scripts/build_geodata.py
└── workflows/GeoLite.yml
```

Allow workflow writes to Contents, then manually run **Build and publish IPCalcDuo GeoLite data** in Actions. The first successful run creates the `data-latest` prerelease.

The workflow uses the built-in `GITHUB_TOKEN`; no separate personal access token is needed.

### Sources and licensing

This product includes GeoLite Data created by MaxMind, available from <https://www.maxmind.com>.

- GeoLite EULA: <https://www.maxmind.com/en/geolite/eula>
- CC BY-SA 4.0: <https://creativecommons.org/licenses/by-sa/4.0/>
- Upstream distribution: <https://github.com/P3TERX/GeoLite.mmdb>

The data is converted to compact IPv4-only tables with Chinese names preferred. Comply with all applicable upstream terms when using or redistributing the data.

---

作者 / Author: [MagicGlassChan](https://github.com/MagicGlassChan)
