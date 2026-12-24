use monumenta::player::Player;

use simplelog::*;

use std::{
    env,
    fs::File,
    io::{BufReader, prelude::*},
};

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
        println!("Usage: redis_reset_scores <domain> <objectives_list_file>");
        return Ok(());
    }

    args.remove(0);

    let domain = args.remove(0);
    let objectives_file = args.remove(0);
    let mut objectives = vec![];

    let file = File::open(objectives_file)?;
    let reader = BufReader::new(file);

    for line in reader.lines() {
        let mut objective = line?;
        objective.retain(|c| !c.is_whitespace());
        objectives.push(objective);
    }

    println!("Objectives to remove:");
    for objective in &objectives {
        println!("  {}", objective);
    }

    let client = redis::Client::open("redis://127.0.0.1/")?;
    let mut con: redis::Connection = client.get_connection()?;

    println!("Removing objectives...");

    let mut num_players = 0;
    let mut failed: usize = 0;
    for uuid in Player::scan_redis_uuids(&domain, &client)? {
        let mut player = Player::new(uuid?);
        if let Err(err) = player.load_redis(&domain, &mut con) {
            eprintln!("{}", err);
            failed += 1;
            continue;
        }
        if let Some(scores) = &mut player.scores {
            for objective in &objectives {
                scores.remove(objective);
            }
            player.update_history(&format!("Removed {} scoreboard objectives", objectives.len()));
            if let Err(err) = player.save_redis(&domain, &mut con) {
                eprintln!("Failed to save {}: {}", player.uuid, err);
                failed += 1;
                continue;
            }
            num_players += 1;
        }
    }

    println!("Removed {} objectives from {} players", objectives.len(), num_players);
    if failed > 0 {
        eprintln!("{} players failed", failed);
    }

    Ok(())
}
