//use std::collections::{BTreeMap, HashSet};
use std::sync::LazyLock;
use anyhow::bail;
use redis::Commands;
use regex::Regex;
use uuid::Uuid;

fn locations_key(domain: &str) -> String {
    format!("{}:bungee:locations", domain)
}

static SHARD_REGEX: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new("(?mu)([a-z0-9]+)(?:-([a-z]+))?(?:-([0-9]+))?").unwrap()
});

pub fn get_base_name(shard_name: &str) -> anyhow::Result<String> {
    let mut matches = SHARD_REGEX.captures_iter(shard_name);
    let result: String = match matches.next() {
        None => {bail!("Found no valid shard name");},
        Some(captures) => {
            match captures.get(1) {
                None => {bail!("Shard name has no base name, somehow?");}
                Some(base_name) => {base_name.as_str().to_string()}
            }
        },
    };
    match matches.next() {
        Some(_) => {bail!("Got more than one shard name")},
        None => {},
    };
    Ok(result)
}

pub fn get_shard(con: &mut redis::Connection, domain: &str, uuid: &Uuid) -> anyhow::Result<String> {
    let locations_key: String = locations_key(domain);
    let uuidstr: String = uuid.hyphenated().to_string();
    let shard: String = con.hget(locations_key, uuidstr)?;
    Ok(shard)
}

pub fn set_shard(con: &mut redis::Connection, domain: &str, uuid: &Uuid, shard: &str) -> anyhow::Result<()> {
    let locations_key: String = locations_key(domain);
    let uuidstr: String = uuid.hyphenated().to_string();
    con.hset::<_, _, _, ()>(locations_key, uuidstr, shard.to_string())?;
    Ok(())
}

pub fn reset_shard(con: &mut redis::Connection, domain: &str, uuid: &Uuid) -> anyhow::Result<()> {
    let locations_key: String = locations_key(domain);
    let uuidstr: String = uuid.hyphenated().to_string();
    con.hdel::<_, _, ()>(locations_key, uuidstr)?;
    Ok(())
}

pub fn iter_player_shards<'a>(con: &'a mut redis::Connection, domain: &'a str) -> anyhow::Result<redis::Iter<'a, (String, String)>> {
    let locations_key: String = locations_key(domain);
    let iter: redis::Iter<'a, (String, String)> = con.hscan(locations_key)?;
    Ok(iter)
}
