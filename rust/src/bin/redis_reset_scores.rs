use monumenta::player::Player;

use simplelog::*;

use std::env;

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
        println!("Usage: redis_reset_scores <domain> <objective>");
        return Ok(());
    }

    args.remove(0);

    let domain = args.remove(0);
    let objective = args.remove(0);

    let client = redis::Client::open("redis://127.0.0.1/")?;
    let mut con: redis::Connection = client.get_connection()?;

    let mut failed: usize = 0;
    for uuid in Player::scan_redis_uuids(&domain, &client)? {
        let mut player = Player::new(uuid?);
        if let Err(err) = player.load_redis(&domain, &mut con) {
            eprintln!("{}", err);
            failed += 1;
            continue;
        }
        if let Some(scores) = &mut player.scores {
            scores.insert(objective.to_string(), 0);
            player.update_history(&format!("Reset scores for {}", &objective));
            if let Err(err) = player.save_redis(&domain, &mut con) {
                eprintln!("Failed to save {}: {}", player.uuid, err);
                failed += 1;
                continue;
            }
        }
        println!("{}", player);
    }
    if failed > 0 {
        eprintln!("{} players failed", failed);
    }

    Ok(())
}
