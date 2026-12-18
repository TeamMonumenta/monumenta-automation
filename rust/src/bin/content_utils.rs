use monumenta::contentdata::ContentData;
use monumenta::player::Player;

use redis::Commands;
use std::{
    collections::{BTreeMap, HashSet},
    env,
};
use uuid::Uuid;

fn usage() {
    println!("Usage: content_utils 'redis://127.0.0.1/' <domain> get <player_name>");
    println!("Usage: content_utils 'redis://127.0.0.1/' <domain> histogram");
    println!("Usage: content_utils 'redis://127.0.0.1/' <domain> transfer <player_name> <content> <description>");
    println!(
        "Usage: content_utils 'redis://127.0.0.1/' <domain> bulk_transfer <comma_separated_sources> <comma_separated_destinations> <description>"
    );
    println!("Usage: content_utils 'redis://127.0.0.1/' <domain> reset <player_name> <description>");
    println!("");
    println!("Example: content_utils 'redis://127.0.0.1/' play get NickNackGus");
    println!("Example: content_utils 'redis://127.0.0.1/' play histogram");
    println!("Example: content_utils 'redis://127.0.0.1/' play transfer NickNackGus valley Build is offline");
    println!(
        "Example: content_utils 'redis://127.0.0.1/' play bulk_transfer plots,playerplots,guildplots valley Plots are down for maintenance"
    );
    println!("Usage: content_utils 'redis://127.0.0.1/' play reset NickNackGus Testing the tutorial");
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
        "histogram" => histogram(&client, &mut con, &domain, &mut args),
        "transfer" => transfer(&mut con, &domain, &mut args),
        "bulk_transfer" => bulk_transfer(&client, &mut con, &domain, &mut args),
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
    let mut player = Player::new(uuid);
    let _ = player.load_redis_contentdata(&domain, con)?;

    if let Some(content_data) = &player.contentdata {
        println!("The content for {} is {}", player_name, &content_data.get_id());
    } else {
        println!("The content for {} is not_set", player_name);
    }

    Ok(())
}

fn histogram(client: &redis::Client, con: &mut redis::Connection, domain: &str, args: &mut [String]) -> anyhow::Result<()> {
    if !args.is_empty() {
        usage();
        return Ok(());
    }

    println!("Histogram:");
    let mut total_players: usize = 0;
    let mut player_counts: BTreeMap<String, usize> = BTreeMap::new();
    let mut failed: usize = 0;
    for uuid in Player::scan_redis_uuids(&domain, client)? {
        let mut player = Player::new(uuid?);
        if let Err(err) = player.load_redis_contentdata(&domain, con) {
            eprintln!("Failed to load content for {}: {}", player.uuid, err);
            failed += 1;
            continue;
        }
        total_players += 1;
        let content: String = if let Some(content_data) = &player.contentdata {content_data.get_id()} else {"not_set".to_string()};

        match player_counts.get(&content) {
            Some(&old_count) => {
                player_counts.insert(content, 1 + old_count);
            }
            None => {
                player_counts.insert(content, 1);
            }
        }
    }

    let header_content: String = "Content".to_string();
    let header_count: String = "Count".to_string();
    let header_histogram: String = "Histogram (log2)".to_string();

    let mut max_content_width: usize = header_content.len();
    let mut max_count_width: usize = header_count.len();
    for (content, count) in &player_counts {
        let test_size: usize = content.to_string().len();
        if test_size > max_content_width {
            max_content_width = test_size;
        }

        let test_size: usize = format!("{count}", count = count).len();
        if test_size > max_count_width {
            max_count_width = test_size;
        }
    }

    println!(
        "{content:<max_content_width$} │ {count:>max_count_width$} │ {bar}",
        content = header_content,
        max_content_width = max_content_width,
        count = header_count,
        max_count_width = max_count_width,
        bar = header_histogram
    );
    println!(
        "{}─┼─{}─┼─{}",
        "─".repeat(max_content_width),
        "─".repeat(max_count_width),
        "─".repeat(header_histogram.len())
    );
    for (content, count) in &player_counts {
        println!(
            "{content:<max_content_width$} │ {count:>max_count_width$} │ {bar}",
            content = content,
            max_content_width = max_content_width,
            count = count,
            max_count_width = max_count_width,
            bar = "━".repeat(histogram_len(*count))
        );
    }

    println!("There are {} players across {} content.", total_players, player_counts.len());
    if failed > 0 {
        eprintln!("{} players failed and are not counted", failed);
    }
    Ok(())
}

fn histogram_len(count: usize) -> usize {
    (count as f32 + 1.).log2().ceil() as usize
}

fn transfer(con: &mut redis::Connection, domain: &str, args: &mut Vec<String>) -> anyhow::Result<()> {
    if args.len() < 3 {
        usage();
        return Ok(());
    }

    let player_name = args.remove(0);
    let uuid_str: String = con.hget("name2uuid", &player_name)?;
    let uuid: Uuid = Uuid::parse_str(&uuid_str).unwrap();
    let content: String = args.remove(0);
    let history = args.join(" ");

    let mut content_data: ContentData = ContentData::new();
    content_data.set_id(&content);

    let mut player = Player::new(uuid);
    let _ = player.load_redis(&domain, con)?;
    player.contentdata = Some(content_data);
    player.update_history(&history);
    player.save_redis(&domain, con)?;

    println!("Transferred {} to {}", player_name, content);

    Ok(())
}

fn bulk_transfer(client: &redis::Client, con: &mut redis::Connection, domain: &String, args: &mut Vec<String>) -> anyhow::Result<()> {
    if args.len() < 3 {
        usage();
        return Ok(());
    }

    let from_multi_content_str = args.remove(0);
    let mut from_multi_content: HashSet<String> = HashSet::new();
    println!("Transferring players from the content(s):");
    for from_content in from_multi_content_str.split(",") {
        println!("- {}", from_content);
        from_multi_content.insert(from_content.to_string());
    }

    let to_multi_content_str: String = args.remove(0);
    let mut to_multi_content_vec: Vec<String> = Vec::new();
    println!("...to the content(s):");
    for to_content_str in to_multi_content_str.split(",") {
        println!("- {}", to_content_str);
        let to_content: String = to_content_str.to_string();
        to_multi_content_vec.push(to_content);
    }

    let history = args.join(" ");

    println!("Transferring...");
    let mut transferred: usize = 0;
    let mut to_index: usize = 0;
    let mut failed: usize = 0;
    for uuid in Player::scan_redis_uuids(&domain, client)? {
        let mut player = Player::new(uuid?);
        if let Err(err) = player.load_redis_contentdata(domain, con) {
            eprintln!("Failed to load content for {}: {}", player.uuid, err);
            failed += 1;
            continue;
        }
        let from_content: String = if let Some(content_data) = &player.contentdata {content_data.get_id()} else {"not_set".to_string()};

        if from_multi_content.contains(&from_content) {
            let to_content: &String = to_multi_content_vec.get(to_index).unwrap();
            to_index = (to_index + 1) % to_multi_content_vec.len();
            let mut content_data: ContentData = ContentData::new();
            content_data.set_id(&to_content);

            if let Err(err) = player.load_redis(domain, con) {
                eprintln!("{}", err);
                failed += 1;
                continue;
            }
            player.contentdata = Some(content_data);
            player.update_history(&history);
            if let Err(err) = player.save_redis(&domain, con) {
                eprintln!("Failed to save {}: {}", player.uuid, err);
                failed += 1;
                continue;
            }
            transferred += 1;
        }
    }
    println!("Transferred {} players", transferred);
    if failed > 0 {
        eprintln!("{} players failed and were not transferred", failed);
    }

    Ok(())
}

fn reset(con: &mut redis::Connection, domain: &String, args: &mut Vec<String>) -> anyhow::Result<()> {
    if args.len() < 2 {
        usage();
        return Ok(());
    }

    let player_name = args.remove(0);
    let uuid_str: String = con.hget("name2uuid", &player_name)?;
    let uuid: Uuid = Uuid::parse_str(&uuid_str).unwrap();
    let history = args.join(" ");

    let content_data: ContentData = ContentData::new();
    // Content ID intentionally not set

    let mut player = Player::new(uuid);
    let _ = player.load_redis(&domain, con)?;
    player.contentdata = Some(content_data);
    player.update_history(&history);
    player.save_redis(&domain, con)?;

    println!("Reset the content for {}", player_name);

    Ok(())
}
