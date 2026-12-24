use crate::shard;
use crate::advancements::Advancements;
use crate::contentdata::ContentData;
use crate::stats::Stats;
use crate::world::World;

use anyhow::{self, bail};
use log::warn;
use redis::Commands;
use uuid::Uuid;

use std::{
    collections::{HashMap, HashSet},
    fmt, fs,
    io::Read,
    path::Path,
    time::{SystemTime, UNIX_EPOCH},
};

/* Returned by Player::scan_redis_uuids */
pub struct RedisPlayerUuids {
    con: redis::Connection,
    pattern: String,
    cursor: u64,
    finished: bool,
    page: std::vec::IntoIter<String>,
    /* SCAN may return a key more than once */
    seen: HashSet<Uuid>,
}

impl Iterator for RedisPlayerUuids {
    type Item = anyhow::Result<Uuid>;

    fn next(&mut self) -> Option<Self::Item> {
        loop {
            if let Some(key) = self.page.next() {
                let split: Vec<&str> = key.split(":").collect();
                if split.len() < 3 {
                    warn!("Found unrecognized player data key: {}", key);
                    continue;
                }
                match Uuid::parse_str(split[2]) {
                    Ok(uuid) => {
                        if self.seen.insert(uuid) {
                            return Some(Ok(uuid));
                        }
                    }
                    Err(err) => warn!("Found player data key with an invalid UUID: {}: {}", key, err),
                }
                continue;
            }

            if self.finished {
                return None;
            }

            let result: redis::RedisResult<(u64, Vec<String>)> = redis::cmd("SCAN")
                .arg(self.cursor)
                .arg("MATCH")
                .arg(&self.pattern)
                .arg("COUNT")
                .arg(1000)
                .query(&mut self.con);
            match result {
                Ok((cursor, keys)) => {
                    self.cursor = cursor;
                    self.finished = cursor == 0;
                    self.page = keys.into_iter();
                }
                Err(err) => {
                    self.finished = true;
                    return Some(Err(err.into()));
                }
            }
        }
    }
}

#[derive(Clone)]
pub struct Player {
    pub uuid: Uuid,
    pub name: Option<String>,
    pub playerdata: Option<nbt::Blob>,
    pub advancements: Option<Advancements>,
    pub scores: Option<HashMap<String, i32>>,
    pub stats: Option<Stats>,
    pub plugindata: Option<HashMap<String, serde_json::Value>>,
    pub contentdata: Option<ContentData>,
    pub sharddata: Option<HashMap<String, String>>,
    pub remotedata: Option<HashMap<String, String>>,
    pub history: Option<String>,
}

impl fmt::Display for Player {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(
            f,
            "{}: name={}, data={}, advancements={}, scores={}, stats={}, plugindata={}, contentdata={}, sharddata={}, remotedata={}, history={}",
            self.uuid,
            if let Some(name) = &self.name { name } else { "?" },
            if self.playerdata.is_some() { "Some" } else { "None" },
            if self.advancements.is_some() { "Some" } else { "None" },
            if self.scores.is_some() { "Some" } else { "None" },
            if self.stats.is_some() { "Some" } else { "None" },
            if self.plugindata.is_some() { "Some" } else { "None" },
            if self.contentdata.is_some() { "Some" } else { "None" },
            if self.sharddata.is_some() { "Some" } else { "None" },
            if self.remotedata.is_some() { "Some" } else { "None" },
            if let Some(history) = &self.history { history } else { "None" }
        )
    }
}

impl fmt::Debug for Player {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(
            f,
            "{}: history={}\n  name={},\n  data={},\n  advancements={},\n  scores={},\n  stats={},\n  plugindata={},\n  contentdata={},\n  sharddata={},\n  remotedata={}",
            self.uuid,
            if let Some(history) = &self.history { history } else { "None" },
            if let Some(name) = &self.name { name } else { "?" },
            if let Some(data) = &self.playerdata { format!("{:?}", data) } else { "None".to_string() },
            if let Some(advancements) = &self.advancements {
                advancements.to_string_pretty()
            } else {
                "None".to_string()
            },
            if let Some(scores) = &self.scores { format!("{:?}", scores) } else { "None".to_string() },
            if let Some(stats) = &self.stats {
                stats.to_string_pretty()
            } else {
                "None".to_string()
            },
            if let Some(plugindata) = &self.plugindata {
                format!("{:?}", plugindata)
            } else {
                "None".to_string()
            },
            if let Some(contentdata) = &self.contentdata {
                contentdata.to_string_pretty()
            } else {
                "None".to_string()
            },
            if let Some(sharddata) = &self.sharddata { format!("{:?}", sharddata) } else { "None".to_string() },
            if let Some(remotedata) = &self.remotedata {
                format!("{:?}", remotedata)
            } else {
                "None".to_string()
            }
        )
    }
}

impl Player {
    pub fn new(uuid: Uuid) -> Player {
        Player {
            uuid,
            name: None,
            playerdata: None,
            advancements: None,
            scores: None,
            stats: None,
            plugindata: None,
            contentdata: None,
            sharddata: None,
            remotedata: None,
            history: None,
        }
    }

    pub fn from_name(name: &str, con: &mut redis::Connection) -> anyhow::Result<Player> {
        let player_uuid_str: String = match con.hget("name2uuid", name) {
            Ok(player_uuid_str) => {
                player_uuid_str
            },
            _ => {
                bail!("Could not find matching player UUID for name {}", name);
            }
        };
        let uuid = Uuid::parse_str(&player_uuid_str)?;

        Ok(Player {
            uuid,
            name: None,
            playerdata: None,
            advancements: None,
            scores: None,
            stats: None,
            plugindata: None,
            contentdata: None,
            sharddata: None,
            remotedata: None,
            history: None,
        })
    }

    pub fn get_name(uuid: &Uuid, con: &mut redis::Connection) -> anyhow::Result<String> {
        let player_name: String = con.hget("uuid2name", uuid.hyphenated().to_string())?;
        Ok(player_name)
    }

    /*
     * Iterates over the UUIDs of every player with data in this domain, fetching them from redis
     * a page at a time as the caller goes, on a connection of its own. Create each Player inside
     * the loop (Player::new(uuid)) so that its data is dropped before the next one is loaded.
     */
    pub fn scan_redis_uuids(domain: &str, client: &redis::Client) -> anyhow::Result<RedisPlayerUuids> {
        Ok(RedisPlayerUuids {
            con: client.get_connection()?,
            pattern: format!("{}:playerdata:*:data", domain),
            cursor: 0,
            finished: false,
            page: Vec::new().into_iter(),
            seen: HashSet::new(),
        })
    }

    pub fn load_world(&mut self, world: &World) -> anyhow::Result<()> {
        self.load_world_player_data(world)?;
        self.load_world_advancements(world)?;
        self.load_world_scores(world)?;
        self.load_world_stats(world)?;
        self.plugindata = Some(HashMap::new());
        self.contentdata = Some(ContentData::new());
        self.update_history(&world.get_name());
        Ok(())
    }

    pub fn load_world_player_data(&mut self, world: &World) -> anyhow::Result<()> {
        let mut contents = Vec::new();
        world.get_player_data_file(&self.uuid)?.read_to_end(&mut contents)?;
        self.load_player_data_common(contents)
    }

    pub fn load_world_advancements(&mut self, world: &World) -> anyhow::Result<()> {
        self.advancements = Some(Advancements::load_from_file(&mut world.get_player_advancements_file(&self.uuid)?)?);
        Ok(())
    }

    pub fn load_world_scores(&mut self, world: &World) -> anyhow::Result<()> {
        if let Some(name) = &self.name {
            self.scores = Some(world.get_player_scores(name)?);
            Ok(())
        } else {
            bail!("Player name not known - try loading player data first")
        }
    }

    pub fn load_world_stats(&mut self, world: &World) -> anyhow::Result<()> {
        // Stats are optional - a world may not have a stats file for every player
        self.stats = match world.get_player_stats_file(&self.uuid) {
            Ok(mut file) => Some(Stats::load_from_file(&mut file)?),
            Err(_) => None,
        };
        Ok(())
    }

    /*
     * Loads every part of the player in a single round trip to redis.
     * The load_redis_* functions below load one part each.
     */
    pub fn load_redis(&mut self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        let values: Vec<redis::Value> = match redis::pipe()
            .lindex(self.redis_key(domain, "data"), 0)
            .lindex(self.redis_key(domain, "advancements"), 0)
            .lindex(self.redis_key(domain, "scores"), 0)
            .lindex(self.redis_key(domain, "stats"), 0)
            .lindex(self.redis_key(domain, "plugins"), 0)
            .lindex(self.redis_key(domain, "content"), 0)
            .lindex(self.redis_key(domain, "history"), 0)
            .hgetall(self.redis_key(domain, "sharddata"))
            .hgetall(self.redis_key(domain, "remotedata"))
            .query(con)
        {
            Ok(values) => values,
            Err(err) => bail!("Failed to load {} from redis: {}", self.uuid.hyphenated(), err),
        };
        let Ok([data, advancements, scores, stats, plugindata, contentdata, history, sharddata, remotedata]) =
            <[redis::Value; 9]>::try_from(values)
        else {
            bail!("Got the wrong number of replies from redis loading {}", self.uuid.hyphenated());
        };

        if let Err(err) = from_reply(data).and_then(|data| self.load_player_data_common(data)) {
            bail!("Failed to load player data for {}: {}", self.uuid.hyphenated(), err);
        }
        if let Err(err) = from_reply(advancements).and_then(|advancements| self.set_advancements_from_redis(advancements)) {
            bail!("Failed to load advancements for {}: {}", self.uuid.hyphenated(), err);
        }
        if let Err(err) = from_reply(scores).and_then(|scores| self.set_scores_from_redis(scores)) {
            bail!("Failed to load scores for {}: {}", self.uuid.hyphenated(), err);
        }
        if let Err(err) = from_reply(stats).and_then(|stats| self.set_stats_from_redis(stats)) {
            bail!("Failed to load stats for {}: {}", self.uuid.hyphenated(), err);
        }
        if let Err(err) = from_reply(plugindata).and_then(|plugindata| self.set_plugindata_from_redis(plugindata)) {
            bail!("Failed to load plugindata for {}: {}", self.uuid.hyphenated(), err);
        }
        if let Err(err) = from_reply(contentdata).and_then(|contentdata| self.set_contentdata_from_redis(contentdata)) {
            bail!("Failed to load contentdata for {}: {}", self.uuid.hyphenated(), err);
        }
        if let Err(err) = from_reply(history).map(|history| self.history = Some(history)) {
            bail!("Failed to load history for {}: {}", self.uuid.hyphenated(), err);
        }
        self.sharddata = hash_from_redis(redis::from_owned_redis_value(sharddata));
        self.remotedata = hash_from_redis(redis::from_owned_redis_value(remotedata));
        Ok(())
    }

    pub fn load_redis_player_data(&mut self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        let data: Vec<u8> = con.lindex(self.redis_key(domain, "data"), 0)?;
        self.load_player_data_common(data)
    }

    pub fn load_redis_advancements(&mut self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        let advancements: String = con.lindex(self.redis_key(domain, "advancements"), 0)?;
        self.set_advancements_from_redis(advancements)
    }

    pub fn load_redis_scores(&mut self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        let scores: String = con.lindex(self.redis_key(domain, "scores"), 0)?;
        self.set_scores_from_redis(scores)
    }

    pub fn load_redis_stats(&mut self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        let stats: Option<String> = con.lindex(self.redis_key(domain, "stats"), 0)?;
        self.set_stats_from_redis(stats)
    }

    pub fn load_redis_plugindata(&mut self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        let plugindata: String = con.lindex(self.redis_key(domain, "plugins"), 0)?;
        self.set_plugindata_from_redis(plugindata)
    }

    pub fn load_redis_contentdata(&mut self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        let contentdata: Option<String> = con.lindex(self.redis_key(domain, "content"), 0)?;
        self.set_contentdata_from_redis(contentdata)
    }

    pub fn load_redis_sharddata(&mut self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        self.sharddata = hash_from_redis(con.hgetall(self.redis_key(domain, "sharddata")));
        Ok(())
    }

    pub fn load_redis_remotedata(&mut self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        self.remotedata = hash_from_redis(con.hgetall(self.redis_key(domain, "remotedata")));
        Ok(())
    }

    pub fn load_redis_history(&mut self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        self.history = Some(con.lindex(self.redis_key(domain, "history"), 0)?);
        Ok(())
    }

    /* Saves every part of the player in a single round trip to redis */
    pub fn save_redis(&self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        let mut pipe = redis::pipe();
        self.queue_save_player_data(&mut pipe, domain)?;
        self.queue_save_advancements(&mut pipe, domain);
        self.queue_save_scores(&mut pipe, domain)?;
        self.queue_save_stats(&mut pipe, domain, con)?;
        self.queue_save_plugindata(&mut pipe, domain)?;
        self.queue_save_contentdata(&mut pipe, domain);
        self.queue_save_sharddata(&mut pipe, domain);
        self.queue_save_remotedata(&mut pipe, domain);
        self.queue_save_history(&mut pipe, domain);
        pipe.query::<()>(con)?;
        Ok(())
    }

    pub fn trim_redis_history(
        &mut self,
        domain: &str,
        con: &mut redis::Connection,
        count: isize,
    ) -> anyhow::Result<()> {
        let mut pipe = redis::pipe();
        for part in ["history", "scores", "plugins", "content", "advancements", "stats", "data"] {
            pipe.ltrim(self.redis_key(domain, part), 0, count - 1);
        }
        pipe.query::<()>(con)?;
        Ok(())
    }

    pub fn del(&mut self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        let keys: Vec<String> = [
            "history", "scores", "plugins", "content", "advancements", "stats", "data", "sharddata", "remotedata",
        ]
        .iter()
        .map(|part| self.redis_key(domain, part))
        .collect();
        con.del::<_, ()>(keys)?;
        Ok(())
    }

    pub fn get_shard(&self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<String> {
        shard::get_shard(con, domain, &self.uuid)
    }

    pub fn set_shard(&self, domain: &str, con: &mut redis::Connection, shard: &str) -> anyhow::Result<()> {
        shard::set_shard(con, domain, &self.uuid, shard)
    }

    pub fn reset_shard(&self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        shard::reset_shard(con, domain, &self.uuid)
    }

    pub fn save_dir(&self, basepath: &str) -> anyhow::Result<()> {
        let basepath = Path::new(basepath);
        let uuidstr = self.uuid.hyphenated().to_string();

        self.save_file_player_data(basepath.join(format!("playerdata/{}.dat", uuidstr)).to_str().unwrap())?;
        self.save_file_advancements(
            basepath
                .join(format!("advancements/{}.json", uuidstr))
                .to_str()
                .unwrap(),
        )?;
        self.save_file_scores(basepath.join(format!("scores/{}.json", uuidstr)).to_str().unwrap())?;
        self.save_file_stats(
            basepath
                .join(format!("stats/{}.json", uuidstr))
                .to_str()
                .unwrap(),
        )?;
        self.save_file_plugindata(basepath.join(format!("plugindata/{}.json", uuidstr)).to_str().unwrap())?;
        self.save_file_contentdata(basepath.join(format!("contentdata/{}.json", uuidstr)).to_str().unwrap())?;
        self.save_file_sharddata(basepath.join(format!("sharddata/{}.json", uuidstr)).to_str().unwrap())?;
        self.save_file_remotedata(basepath.join(format!("remotedata/{}.json", uuidstr)).to_str().unwrap())?;
        self.save_file_history(basepath.join(format!("history/{}.txt", uuidstr)).to_str().unwrap())?;
        Ok(())
    }

    pub fn save_file_player_data(&self, filepath: &str) -> anyhow::Result<()> {
        let path = Path::new(filepath);
        fs::create_dir_all(path.parent().unwrap().to_str().unwrap())?;

        if let Some(playerdata) = &self.playerdata {
            let mut contents: Vec<u8> = Vec::new();
            playerdata.to_gzip_writer(&mut contents)?;
            fs::write(filepath, contents)?;
        }
        Ok(())
    }

    pub fn save_file_advancements(&self, filepath: &str) -> anyhow::Result<()> {
        let path = Path::new(filepath);
        fs::create_dir_all(path.parent().unwrap().to_str().unwrap())?;

        if let Some(advancements) = &self.advancements {
            fs::write(filepath, advancements.to_string())?;
        }
        Ok(())
    }

    pub fn save_file_scores(&self, filepath: &str) -> anyhow::Result<()> {
        let path = Path::new(filepath);
        fs::create_dir_all(path.parent().unwrap().to_str().unwrap())?;

        if let Some(scores) = &self.scores {
            let scores: String = serde_json::to_string(scores)?;
            fs::write(filepath, scores)?;
        }
        Ok(())
    }

    pub fn save_file_stats(&self, filepath: &str) -> anyhow::Result<()> {
        let path = Path::new(filepath);
        fs::create_dir_all(path.parent().unwrap().to_str().unwrap())?;

        if let Some(stats) = &self.stats {
            fs::write(filepath, stats.to_string())?;
        }
        Ok(())
    }

    pub fn save_file_plugindata(&self, filepath: &str) -> anyhow::Result<()> {
        let path = Path::new(filepath);
        fs::create_dir_all(path.parent().unwrap().to_str().unwrap())?;

        if let Some(plugindata) = &self.plugindata {
            let plugindata: String = serde_json::to_string(plugindata)?;
            fs::write(filepath, plugindata)?;
        }
        Ok(())
    }

    pub fn save_file_contentdata(&self, filepath: &str) -> anyhow::Result<()> {
        let path = Path::new(filepath);
        fs::create_dir_all(path.parent().unwrap().to_str().unwrap())?;

        if let Some(contentdata) = &self.contentdata {
            fs::write(filepath, contentdata.to_string())?;
        }
        Ok(())
    }

    pub fn save_file_sharddata(&self, filepath: &str) -> anyhow::Result<()> {
        let path = Path::new(filepath);
        fs::create_dir_all(path.parent().unwrap().to_str().unwrap())?;

        if let Some(sharddata) = &self.sharddata {
            let sharddata: String = serde_json::to_string(sharddata)?;
            fs::write(filepath, sharddata)?;
        }
        Ok(())
    }

    pub fn save_file_remotedata(&self, filepath: &str) -> anyhow::Result<()> {
        let path = Path::new(filepath);
        fs::create_dir_all(path.parent().unwrap().to_str().unwrap())?;

        if let Some(remotedata) = &self.remotedata {
            let remotedata: String = serde_json::to_string(remotedata)?;
            fs::write(filepath, remotedata)?;
        }
        Ok(())
    }

    pub fn save_file_history(&self, filepath: &str) -> anyhow::Result<()> {
        let path = Path::new(filepath);
        fs::create_dir_all(path.parent().unwrap().to_str().unwrap())?;

        if let Some(history) = &self.history {
            fs::write(filepath, history)?;
        }
        Ok(())
    }

    pub fn load_dir(&mut self, basepath: &str) -> anyhow::Result<()> {
        let basepath = Path::new(basepath);
        let uuidstr = self.uuid.hyphenated().to_string();

        self.load_file_player_data(&basepath.join(format!("playerdata/{}.dat", uuidstr)))?;
        self.load_file_advancements(&basepath.join(format!("advancements/{}.json", uuidstr)))?;
        self.load_file_scores(&basepath.join(format!("scores/{}.json", uuidstr)))?;
        self.load_file_stats(&basepath.join(format!("stats/{}.json", uuidstr)))?;
        self.load_file_plugindata(&basepath.join(format!("plugindata/{}.json", uuidstr)))?;
        self.load_file_contentdata(&basepath.join(format!("contentdata/{}.json", uuidstr)))?;
        self.load_file_sharddata(&basepath.join(format!("sharddata/{}.json", uuidstr)))?;
        self.load_file_remotedata(&basepath.join(format!("remotedata/{}.json", uuidstr)))?;
        self.load_file_history(&basepath.join(format!("history/{}.txt", uuidstr)))?;
        Ok(())
    }

    pub fn update_history(&mut self, description: &str) {
        self.history = Some(format!(
            "{}|{}|{}",
            description,
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .expect("Time went backwards")
                .as_millis(),
            self.name.as_ref().unwrap_or(&"Unknown".to_string())
        ));
    }

    /********************* Private Functions *********************/

    fn redis_key(&self, domain: &str, part: &str) -> String {
        format!("{}:playerdata:{}:{}", domain, self.uuid.hyphenated(), part)
    }

    fn set_advancements_from_redis(&mut self, advancements: String) -> anyhow::Result<()> {
        self.advancements = Some(Advancements::load_from_string(&advancements)?);
        Ok(())
    }

    fn set_scores_from_redis(&mut self, scores: String) -> anyhow::Result<()> {
        let scores: HashMap<String, i32> = serde_json::from_str(&scores)?;
        self.scores = Some(scores);
        Ok(())
    }

    fn set_stats_from_redis(&mut self, stats: Option<String>) -> anyhow::Result<()> {
        // Stats are optional - players who were wiped or never left the tutorial (pre-2026 update) have none (nil)
        self.stats = match stats {
            Some(stats) => Some(Stats::load_from_string(&stats)?),
            None => None,
        };
        Ok(())
    }

    fn set_plugindata_from_redis(&mut self, plugindata: String) -> anyhow::Result<()> {
        let result = serde_json::from_str(&plugindata);
        if let Err(err) = result {
            bail!("Failed to parse json data: {}\nData: {}", err, plugindata);
        } else if let Ok(result) = result {
            let plugindata: HashMap<String, serde_json::Value> = result;
            self.plugindata = Some(plugindata);
        }
        Ok(())
    }

    fn set_contentdata_from_redis(&mut self, contentdata: Option<String>) -> anyhow::Result<()> {
        // Content is optional, and loads a safe default if absent
        self.contentdata = match contentdata {
            Some(contentdata) => Some(ContentData::load_from_string(&contentdata)?),
            None => Some(ContentData::new()),
        };
        Ok(())
    }

    fn queue_save_player_data(&self, pipe: &mut redis::Pipeline, domain: &str) -> anyhow::Result<()> {
        if let Some(playerdata) = &self.playerdata {
            let mut contents: Vec<u8> = Vec::new();
            playerdata.to_gzip_writer(&mut contents)?;
            pipe.lpush(self.redis_key(domain, "data"), contents);
        }
        Ok(())
    }

    fn queue_save_advancements(&self, pipe: &mut redis::Pipeline, domain: &str) {
        if let Some(advancements) = &self.advancements {
            pipe.lpush(self.redis_key(domain, "advancements"), advancements.to_string());
        }
    }

    fn queue_save_scores(&self, pipe: &mut redis::Pipeline, domain: &str) -> anyhow::Result<()> {
        if let Some(scores) = &self.scores {
            let scores: String = serde_json::to_string(scores)?;
            pipe.lpush(self.redis_key(domain, "scores"), scores);
        }
        Ok(())
    }

    fn queue_save_stats(&self, pipe: &mut redis::Pipeline, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        let key = self.redis_key(domain, "stats");
        if let Some(stats) = &self.stats {
            pipe.lpush(key, stats.to_string());
        } else {
            // No stats in this save (e.g. one from before stats were stored): push the current stats again, if
            // there are any, so the stats list stays lined up with the others
            let current: Option<String> = con.lindex(&key, 0)?;
            if let Some(current) = current {
                pipe.lpush(key, current);
            }
        }
        Ok(())
    }

    /* This one needs to be public at least for now to migrate data */
    pub fn save_redis_plugindata(&self, domain: &str, con: &mut redis::Connection) -> anyhow::Result<()> {
        let mut pipe = redis::pipe();
        self.queue_save_plugindata(&mut pipe, domain)?;
        pipe.query::<()>(con)?;
        Ok(())
    }

    fn queue_save_plugindata(&self, pipe: &mut redis::Pipeline, domain: &str) -> anyhow::Result<()> {
        if let Some(plugindata) = &self.plugindata {
            let plugindata: String = serde_json::to_string(plugindata)?;
            pipe.lpush(self.redis_key(domain, "plugins"), plugindata);
        }
        Ok(())
    }

    fn queue_save_contentdata(&self, pipe: &mut redis::Pipeline, domain: &str) {
        if let Some(contentdata) = &self.contentdata {
            pipe.lpush(self.redis_key(domain, "content"), contentdata.to_string());
        }
    }

    fn queue_save_sharddata(&self, pipe: &mut redis::Pipeline, domain: &str) {
        if let Some(sharddata) = &self.sharddata {
            queue_replace_hash(pipe, self.redis_key(domain, "sharddata"), sharddata);
        }
    }

    fn queue_save_remotedata(&self, pipe: &mut redis::Pipeline, domain: &str) {
        if let Some(remotedata) = &self.remotedata {
            queue_replace_hash(pipe, self.redis_key(domain, "remotedata"), remotedata);
        }
    }

    fn queue_save_history(&self, pipe: &mut redis::Pipeline, domain: &str) {
        if let Some(history) = &self.history {
            pipe.lpush(self.redis_key(domain, "history"), history);
        }
    }

    fn load_file_player_data(&mut self, path: &Path) -> anyhow::Result<()> {
        let mut contents = Vec::new();
        World::get_file_common(path)?.read_to_end(&mut contents)?;
        self.load_player_data_common(contents)
    }

    fn load_file_advancements(&mut self, path: &Path) -> anyhow::Result<()> {
        self.advancements = Some(Advancements::load_from_file(&mut World::get_file_common(path)?)?);
        Ok(())
    }

    fn load_file_scores(&mut self, path: &Path) -> anyhow::Result<()> {
        let contents = fs::read_to_string(path)?;
        let scores: HashMap<String, i32> = serde_json::from_str(&contents)?;
        self.scores = Some(scores);
        Ok(())
    }

    fn load_file_stats(&mut self, path: &Path) -> anyhow::Result<()> {
        // Stats are optional - save_file_stats() doesn't write a file if the player had none
        self.stats = if path.is_file() {
            Some(Stats::load_from_file(&mut World::get_file_common(path)?)?)
        } else {
            None
        };
        Ok(())
    }

    fn load_file_plugindata(&mut self, path: &Path) -> anyhow::Result<()> {
        let contents = fs::read_to_string(path)?;
        let plugindata: HashMap<String, serde_json::Value> = serde_json::from_str(&contents)?;
        self.plugindata = Some(plugindata);
        Ok(())
    }

    fn load_file_contentdata(&mut self, path: &Path) -> anyhow::Result<()> {
        // Content is optional, and loads a safe default if absent
        self.contentdata = if path.is_file() {
            let contents = fs::read_to_string(path)?;
            Some(ContentData::load_from_string(&contents)?)
        } else {
            Some(ContentData::new())
        };
        Ok(())
    }

    fn load_file_sharddata(&mut self, path: &Path) -> anyhow::Result<()> {
        self.sharddata = match fs::read_to_string(path) {
            Ok(contents) => Some(serde_json::from_str(&contents)?),
            _ => None,
        };
        Ok(())
    }

    fn load_file_remotedata(&mut self, path: &Path) -> anyhow::Result<()> {
        self.remotedata = match fs::read_to_string(path) {
            Ok(contents) => Some(serde_json::from_str(&contents)?),
            _ => None,
        };
        Ok(())
    }

    fn load_file_history(&mut self, path: &Path) -> anyhow::Result<()> {
        let contents = fs::read_to_string(path)?;
        self.history = Some(contents);
        Ok(())
    }

    fn load_player_data_common(&mut self, contents: Vec<u8>) -> anyhow::Result<()> {
        let mut src = std::io::Cursor::new(&contents[..]);
        let blob = nbt::Blob::from_gzip_reader(&mut src)?;

        // Grab the player's last known name from the data
        if let Some(nbt::Value::Compound(bukkit_compound)) = blob.get("bukkit")
            && let Some(nbt::Value::String(name)) = bukkit_compound.get("lastKnownName")
        {
            self.name = Some(name.to_string());
        }

        self.playerdata = Some(blob);
        Ok(())
    }
}

fn from_reply<T: redis::FromRedisValue>(value: redis::Value) -> anyhow::Result<T> {
    Ok(redis::from_owned_redis_value(value)?)
}

/* An empty or unreadable hash in redis loads as None */
fn hash_from_redis(hash: redis::RedisResult<HashMap<String, String>>) -> Option<HashMap<String, String>> {
    match hash {
        Ok(hash) if !hash.is_empty() => Some(hash),
        _ => None,
    }
}

fn queue_replace_hash(pipe: &mut redis::Pipeline, key: String, hash: &HashMap<String, String>) {
    pipe.del(&key);
    if !hash.is_empty() {
        let fields: Vec<(&String, &String)> = hash.iter().collect();
        pipe.hset_multiple(key, &fields);
    }
}
