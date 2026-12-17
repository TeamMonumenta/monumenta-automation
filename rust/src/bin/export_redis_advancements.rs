use monumenta::player::Player;

use simplelog::*;

use std::{env, fs, path::Path};

fn usage() {
    println!("Usage: export_redis_advancements 'redis://127.0.0.1/' <domain> path/to/advancements");
}

fn main() -> anyhow::Result<()> {
    CombinedLogger::init(vec![TermLogger::new(
        LevelFilter::Debug,
        Config::default(),
        TerminalMode::Mixed,
        ColorChoice::Auto,
    ) as Box<dyn SharedLogger>])
    .unwrap();

    let mut args: Vec<String> = env::args().collect();

    if args.len() != 4 {
        usage();
        return Ok(());
    }

    args.remove(0);

    let redis_uri = args.remove(0);

    let domain = args.remove(0);

    // Get the path to the output advancements directory
    let basedir = args.remove(0);
    let basedir = Path::new(&basedir);
    if !basedir.is_dir() {
        fs::create_dir_all(basedir.to_str().unwrap())?;
    }

    let client = redis::Client::open(redis_uri)?;
    let mut con: redis::Connection = client.get_connection()?;

    println!("Exporting advancements...");
    // Iterate while at the same time removing the elements from the returned map
    let mut failed: usize = 0;
    for uuid in Player::scan_redis_uuids(&domain, &client)? {
        let uuid = uuid?;
        let mut player = Player::new(uuid);
        let uuidstr = uuid.hyphenated().to_string();
        let result = player
            .load_redis_advancements(&domain, &mut con)
            .and_then(|_| player.save_file_advancements(basedir.join(format!("{}.json", uuidstr)).to_str().unwrap()));
        if let Err(err) = result {
            eprintln!("Failed to export advancements for {}: {}", uuid, err);
            failed += 1;
        }
    }
    if failed > 0 {
        eprintln!("{} players failed", failed);
    }
    println!("Done");

    Ok(())
}
