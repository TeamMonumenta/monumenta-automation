use monumenta::player::Player;

use redis::Commands;
use simplelog::*;

use std::{collections::HashMap, env};

fn main() -> anyhow::Result<()> {
    CombinedLogger::init(vec![TermLogger::new(
        LevelFilter::Debug,
        Config::default(),
        TerminalMode::Mixed,
        ColorChoice::Auto,
    ) as Box<dyn SharedLogger>])
    .unwrap();

    let mut args: Vec<String> = env::args().collect();

    if args.len() != 3 {
        println!("Usage: save_playerdata_to_redis 'redis://127.0.0.1/' <domain>");
        return Ok(());
    }

    args.remove(0);

    let redis_uri = args.remove(0);
    let domain = args.remove(0);

    let mut uuid2name: HashMap<String, String> = HashMap::new();

    let client = redis::Client::open(redis_uri)?;
    let mut con: redis::Connection = client.get_connection()?;

    let mut failed: usize = 0;
    for uuid in Player::scan_redis_uuids(&domain, &client)? {
        let uuid = uuid?;
        let mut player = Player::new(uuid);
        if let Err(err) = player.load_redis_player_data(&domain, &mut con) {
            eprintln!("Failed to load player data for {}: {}", uuid, err);
            failed += 1;
            continue;
        }
        if let Some(name) = &player.name {
            let uuidstr = uuid.hyphenated().to_string();
            let _: () = con.hset("uuid2name", &uuidstr, name)?;
            let _: () = con.hset("name2uuid", name, &uuidstr)?;
            uuid2name.insert(uuidstr.to_string(), name.to_string());
        }
    }

    println!("\n\nuuid2name:{:?}", uuid2name);
    if failed > 0 {
        eprintln!("{} players failed", failed);
    }

    Ok(())
}
