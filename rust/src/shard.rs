//use std::collections::{BTreeMap, HashSet};
use redis::Commands;
use uuid::Uuid;

fn locations_key(domain: &str) -> String {
    format!("{}:bungee:locations", domain)
}

pub fn get_shard(con: &mut redis::Connection, domain: &str, uuid: &Uuid) -> anyhow::Result<String> {
    let locations_key: String = format!("{}:bungee:locations", domain);
    let uuidstr: String = uuid.hyphenated().to_string();
    let shard: String = con.hget(locations_key, uuidstr)?;
    Ok(shard)
}

pub fn set_shard(con: &mut redis::Connection, domain: &str, uuid: &Uuid, shard: &str) -> anyhow::Result<()> {
    let locations_key: String = format!("{}:bungee:locations", domain);
    let uuidstr: String = uuid.hyphenated().to_string();
    con.hset::<_, _, _, ()>(locations_key, uuidstr, shard.to_string())?;
    Ok(())
}

pub fn reset_shard(con: &mut redis::Connection, domain: &str, uuid: &Uuid) -> anyhow::Result<()> {
    let locations_key: String = format!("{}:bungee:locations", domain);
    let uuidstr: String = uuid.hyphenated().to_string();
    con.hdel::<_, _, ()>(locations_key, uuidstr)?;
    Ok(())
}

pub fn iter_player_shards<'a>(con: &'a mut redis::Connection, domain: &'a str) -> anyhow::Result<redis::Iter<'a, (String, String)>> {
    let locations_key: String = format!("{}:bungee:locations", domain);
    let iter: redis::Iter<'a, (String, String)> = con.hscan(locations_key)?;
    Ok(iter)
}

