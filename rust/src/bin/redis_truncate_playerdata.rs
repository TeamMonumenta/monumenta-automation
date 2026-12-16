use monumenta::player::Player;

use anyhow::{self, bail};
use clap::Parser;
use rayon::prelude::*;
use simplelog::*;
use std::{
    cell::RefCell,
    sync::atomic::{AtomicUsize, Ordering},
};
use uuid::Uuid;

#[derive(Parser, Debug)]
/// Tool to move playerdata between redis to and from a local directory
pub struct Opts {
    /// The address to connect to redis, for example 'redis://127.0.0.1/'
    #[arg(required = true)]
    redis_uri: String,

    /// The domain to pull data from, for example 'play', 'build', 'playerbuild', ...
    #[arg(required = true)]
    domain: String,

    /// How much data to keep
    #[arg(required = true)]
    history_amount_to_keep: u16,
}

// Thread-local connection used to loop over players reusing the same
// connection per thread in the pool
thread_local!(static THREAD_CONNECTIONS: RefCell<Option<redis::Connection>> = const { RefCell::new(None) });

fn main() -> anyhow::Result<()> {
    CombinedLogger::init(vec![TermLogger::new(
        LevelFilter::Debug,
        Config::default(),
        TerminalMode::Mixed,
        ColorChoice::Auto,
    ) as Box<dyn SharedLogger>])
    .unwrap();

    let args = Opts::parse();

    if args.history_amount_to_keep < 1 {
        bail!("History amount to keep must be at least 1");
    }

    // Open the top-level redis client; each thread opens its own connection
    let client = redis::Client::open(args.redis_uri.clone())?;

    println!(
        "Truncating player data to {} {}",
        args.history_amount_to_keep,
        (if args.history_amount_to_keep == 1 { "entry" } else { "entries" })
    );

    let count = AtomicUsize::new(0);
    Player::scan_redis_uuids(&args.domain, &client)?.par_bridge().try_for_each(|uuid| -> anyhow::Result<()> {
        let uuid: Uuid = uuid?;
        count.fetch_add(1, Ordering::Relaxed);
        THREAD_CONNECTIONS.with(|cell| {
            let mut local_con = cell.borrow_mut();

            // Create a new connection once per thread if it is not initialized
            if local_con.is_none() {
                let con = client.get_connection();
                if let Err(err) = con {
                    eprintln!("Failed to open threaded connection: {}", err);
                    return;
                } else if let Ok(con) = con {
                    *local_con = Some(con);
                }
            }
            let con = local_con.as_mut().unwrap();

            let mut player = Player::new(uuid.to_owned());
            if let Err(err) = player.trim_redis_history(&args.domain, con, args.history_amount_to_keep as isize) {
                eprintln!("Failed to trim history for player {}: {}", uuid, err);
            }
        });
        Ok(())
    })?;

    println!(
        "Data for {} players truncated to {} {}",
        count.load(Ordering::Relaxed),
        args.history_amount_to_keep,
        (if args.history_amount_to_keep == 1 { "entry" } else { "entries" })
    );

    Ok(())
}
