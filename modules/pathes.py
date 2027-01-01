from pathlib import Path

root = Path(__file__).resolve().parent.parent

ai = root / "db" / "ai" / "history.json"

config = root / "configs"
defaults = root / "defaults"
db = root / "db"

crocomap = db / "crocodile" / "mappings.json"
crocodile = db / "crocodile" / "game.json"
pending_hints = db / "crocodile" / "pending_hints.json"

mine = db / "timings" / "mine.json"

blacklist = db / "users" / "blacklist.json"
money = db / "users" / "money.json"
nick = db / "users" / "nicks.json"
join_requests = db / "users" / "join_requests.json"
wdraw = db / "users" / "withdraws.json"
referrals = db / "users" / "referrals.json"
crocostat = db / "users" / "crocodile_stat.json"
votes = db / "users" / "votes.json"
vote_seen = db / "users" / "vote_seen.json"
mine_stat = db / "users" / "mine.json"

items = db / "items.json"
tickets = db / "tickets.json"
mailing = db / "mailing.json"
tasks = db / "tasks.json"
ghstars = db / "ghstars.json"
shopc = db / "shop" / "current.json"
shopver = db / "shop" / "version.txt"

cities = db / "cities" / "game.json"
chk_city = db / "cities" / "cities.txt"
bl_city = db / "cities" / "blacklist.txt"

bot = db / "bot"
states = db / "states"
notes = db / "notes"
notes_pic = notes / "pics"
stats = db / "chat_stats"

log = root / "log"
shop_log = log / "shop"

old_states = root / "backup" / "states"
backup_db = root / "backup" / "db"

font = root / "fonts" / "minecraft.ttf"

chart = root / "charts" / "chart.png"

pic = root / "images"
states_pic = pic / "states"
mini_pic = pic / "minimessage"
mini_pic_bg = mini_pic / "bg.png"
