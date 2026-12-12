use monumenta::shard::{get_shard, set_shard, reset_shard, iter_player_shards};

use redis::Commands;
use std::{
    collections::{BTreeMap, HashSet},
    env,
};
use uuid::Uuid;

fn usage() {
    println!("Usage: shard_utils 'redis://127.0.0.1/' <domain> get <player_name>");
    println!("Usage: shard_utils 'redis://127.0.0.1/' <domain> histogram");
    println!("Usage: shard_utils 'redis://127.0.0.1/' <domain> transfer <player_name> <shard>");
    println!(
        "Usage: shard_utils 'redis://127.0.0.1/' <domain> bulk_transfer <comma_separated_sources> <comma_separated_destinations>"
    );
    println!("Usage: shard_utils 'redis://127.0.0.1/' <domain> reset <player_name>");
}

fn main() -> anyhow::Result<()> {
    let mut args: Vec<String> = env::args().collect();

    if args.len() < 4 {
        usage();
        return Ok(());
    }

    args.remove(0);

    let redis_uri = args.remove(0);
    let client = redis::Client::open(redis_uri)?;
    let mut con: redis::Connection = client.get_connection()?;

    let domain = args.remove(0);

    match &args.remove(0)[..] {
        "get" => get(&mut con, &domain, &mut args),
        "histogram" => histogram(&mut con, &domain, &mut args),
        "transfer" => transfer(&mut con, &domain, &mut args),
        "bulk_transfer" => bulk_transfer(&mut con, &domain, &mut args),
        "reset" => reset(&mut con, &domain, &mut args),
        _ => {
            usage();
            Ok(())
        }
    }
}

fn get(con: &mut redis::Connection, domain: &str, args: &mut Vec<String>) -> anyhow::Result<()> {
    if args.len() != 1 {
        usage();
        return Ok(());
    }

    let player_name = args.remove(0);
    let uuid_str: String = con.hget("name2uuid", &player_name)?;
    let uuid: Uuid = Uuid::parse_str(&uuid_str).unwrap();

    let shard: String = get_shard(con, &domain, &uuid)?;

    println!("{} is on {}", player_name, shard);

    Ok(())
}

fn histogram(con: &mut redis::Connection, domain: &str, args: &mut [String]) -> anyhow::Result<()> {
    if !args.is_empty() {
        usage();
        return Ok(());
    }

    println!("Histogram:");
    let mut total_players: usize = 0;
    let mut player_counts: BTreeMap<String, usize> = BTreeMap::new();
    let iter: redis::Iter<'_, (String, String)> = iter_player_shards(con, &domain)?;
    for (_, shard) in iter {
        total_players += 1;
        match player_counts.get(&shard) {
            Some(&old_count) => {
                player_counts.insert(shard, 1 + old_count);
            }
            None => {
                player_counts.insert(shard, 1);
            }
        }
    }

    let header_shard: String = "Shard".to_string();
    let header_count: String = "Count".to_string();
    let header_histogram: String = "Histogram (log2)".to_string();

    let mut max_shard_width: usize = header_shard.len();
    let mut max_count_width: usize = header_count.len();
    for (shard, count) in &player_counts {
        let test_size: usize = shard.to_string().len();
        if test_size > max_shard_width {
            max_shard_width = test_size;
        }

        let test_size: usize = format!("{count}", count = count).len();
        if test_size > max_count_width {
            max_count_width = test_size;
        }
    }

    println!(
        "{shard:<max_shard_width$} │ {count:>max_count_width$} │ {bar}",
        shard = header_shard,
        max_shard_width = max_shard_width,
        count = header_count,
        max_count_width = max_count_width,
        bar = header_histogram
    );
    println!(
        "{}─┼─{}─┼─{}",
        "─".repeat(max_shard_width),
        "─".repeat(max_count_width),
        "─".repeat(header_histogram.len())
    );
    for (shard, count) in &player_counts {
        println!(
            "{shard:<max_shard_width$} │ {count:>max_count_width$} │ {bar}",
            shard = shard,
            max_shard_width = max_shard_width,
            count = count,
            max_count_width = max_count_width,
            bar = "━".repeat(histogram_len(*count))
        );
    }

    println!("There are {} players across {} shards.", total_players, player_counts.len());
    Ok(())
}

fn histogram_len(count: usize) -> usize {
    (count as f32 + 1.).log2().ceil() as usize
}

fn transfer(con: &mut redis::Connection, domain: &str, args: &mut Vec<String>) -> anyhow::Result<()> {
    if args.len() != 2 {
        usage();
        return Ok(());
    }

    let player_name = args.remove(0);
    let uuid_str: String = con.hget("name2uuid", &player_name)?;
    let uuid: Uuid = Uuid::parse_str(&uuid_str).unwrap();

    let shard: String = args.remove(0);
    set_shard(con, &domain, &uuid, &shard)?;

    println!("Transferred {} to {}", player_name, shard);

    Ok(())
}

fn bulk_transfer(con: &mut redis::Connection, domain: &String, args: &mut Vec<String>) -> anyhow::Result<()> {
    if args.len() != 2 {
        usage();
        return Ok(());
    }

    let from_shards_str = args.remove(0);
    let mut from_shards: HashSet<String> = HashSet::new();
    println!("Transferring players from the shard(s):");
    for from_shard in from_shards_str.split(",") {
        println!("- {}", from_shard);
        from_shards.insert(from_shard.to_string());
    }

    let to_shards_str: String = args.remove(0);
    let mut to_shards_vec: Vec<String> = Vec::new();
    println!("...to the shard(s):");
    for to_shard_str in to_shards_str.split(",") {
        println!("- {}", to_shard_str);
        let to_shard: String = to_shard_str.to_string();
        to_shards_vec.push(to_shard);
    }

    println!("Getting list to modify...");
    let mut to_update: HashSet<Uuid> = HashSet::new();
    let iter: redis::Iter<'_, (String, String)> = iter_player_shards(con, &domain)?;
    for (uuid_str, from_shard) in iter {
        if from_shards.contains(&from_shard) {
            let uuid: Uuid = Uuid::parse_str(&uuid_str).unwrap();
            to_update.insert(uuid);
        }
    }
    println!("Applying changes...");
    let mut to_index: usize = 0;
    for uuid in &to_update {
        let to_shard: &String = to_shards_vec.get(to_index).unwrap();
        to_index = (to_index + 1) % to_shards_vec.len();
        set_shard(con, &domain, &uuid, &to_shard)?;
    }
    println!("Transferred {} players", &to_update.len());

    Ok(())
}

fn reset(con: &mut redis::Connection, domain: &String, args: &mut Vec<String>) -> anyhow::Result<()> {
    if args.len() != 1 {
        usage();
        return Ok(());
    }

    let player_name = args.remove(0);
    let uuid_str: String = con.hget("name2uuid", &player_name)?;
    let uuid: Uuid = Uuid::parse_str(&uuid_str).unwrap();
    reset_shard(con, &domain, &uuid)?;

    println!("Reset the shard for {}", player_name);

    Ok(())
}
