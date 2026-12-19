# LumintoBans

<p align="center">
<a href=https://t.me/lumintoch><img src=https://img.shields.io/badge/Sponsored%20by-Luminto-purple?style=for-the-badge&logo=githubsponsors&logoColor=white></a>
<img src="https://img.shields.io/badge/Python-blue?style=for-the-badge&logo=python&logoColor=white" alt="Badge">
<img src="https://img.shields.io/badge/Ruff-FFC131?style=for-the-badge&logo=ruff&logoColor=white" alt="Badge">
<img src="https://img.shields.io/badge/Uv-FFC131?style=for-the-badge&logo=astral&logoColor=white" alt="Badge">
</p>

## 👾 Демо

Посмотреть демо-версию проекта можно [здесь](https://lumintomc.ru/bans).

## 🚀 Развертывание

### Установка

1. `git clone https://github.com/trassert/Luminto.git -b bans`
2. Настроить конфиг:
  ```yaml
  db:
    url: "mysql://user:password@ip:port/bans_table"
  ```
3. `uv run main.py`

### 🛠️ Конфигурация

Любые параметры сайта можно настроить в файле `config.yml`.

### 🌍 Интернационализация

Языки лежат в папке `language`
