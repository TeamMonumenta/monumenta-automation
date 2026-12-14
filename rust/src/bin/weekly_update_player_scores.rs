use std::{
    collections::{HashMap, HashSet},
    env, fs,
    path::Path,
};

use anyhow::{self, bail};
use chrono::prelude::*;
//use rayon::prelude::*;
use simplelog::*;
use uuid::Uuid;

use monumenta::contentdata::ContentData;
use monumenta::dungeon_command_mapping::{DungeonCommandMapping, INSTANCES};
use monumenta::player::Player;
use monumenta::shard::get_base_name;

fn usage() {
    println!("Usage: weekly_update_player_scores 'redis://127.0.0.1/' path/to/directory");
}

fn update_instance(
    mapping: &DungeonCommandMapping,
    player: &mut Player,
    player_shard: &String,
    days_since_epoch: i32,
) {
    let old_content: String = if let Some(content_data) = &player.contentdata {content_data.get_id()} else {"".to_string()};
    let mut player_content: String = old_content.clone();

    if player_content.is_empty() && player_shard == mapping.shard_name {
        player_content = mapping.content_id.to_string();
    }

    if !mapping.instance_name.is_empty() && let Some(scores) = &mut player.scores {
        // misc content already filtered out by instance_name not being empty

        if let (Some(start_objective), Some(max_days_plugin)) = (mapping.start_date_name, mapping.duration_days) {
            // Persistent dungeon/content; remaining objectives optional
            let mut do_reset_scores = false;
            match scores.get(start_objective) {
                Some(start) => {
                    let max_days: i32 = max_days_plugin + 7;
                    if *start != i32::MAX && days_since_epoch < *start {
                        eprintln!(
                            "Got dungeon {} start {} which is in the future! Current days since epoch: {}",
                            start_objective, *start, days_since_epoch
                        );
                    } else if *start == 0 || *start == i32::MAX || days_since_epoch - *start >= max_days {
                        do_reset_scores = true;
                    };
                },
                None => {
                    // Treat as 0, assume an instance score exists without a start date score
                    do_reset_scores = true;
                },
            };
            if do_reset_scores {
                /* Reset all specified objectives on expiration */
                scores.insert(start_objective.to_string(), 0);
                scores.insert(mapping.instance_name.to_string(), 0);
                if let Some(loot_room_name) = mapping.loot_room_name {scores.insert(loot_room_name.to_string(), 0);}
                if let Some(last_visit_name) = mapping.last_visit_name {scores.insert(last_visit_name.to_string(), 0);}
                if player_content == mapping.content_id {
                    player_content = mapping.fallback_content.to_string();
                }
            }
        } else {
            // Overworld/quest/ephemeral content (misc already filtered out); reset every week
            scores.insert(mapping.instance_name.to_string(), 0);
            // LootRoom* objectives intentionally? not reset - strikes can use them to give loot when you exit I think?
            // LastVisit scores not used by strikes/bosses/etc (afaik), but do get reset for overworld instance tracking
            if let Some(last_visit_name) = mapping.last_visit_name {scores.insert(last_visit_name.to_string(), 0);}
            // Also kick the player back to the fallback content when resetting this if needed
            if player_content == mapping.content_id {
                player_content = mapping.fallback_content.to_string();
            }
        }
    } else if !mapping.instance_name.is_empty() && player_content == mapping.content_id {
        // Player has no scores and should be moved to fallback content
        player_content = mapping.fallback_content.to_string();
    }

    if old_content != player_content {
        // Content needs to be updated
        let mut content_data: ContentData = ContentData::new();
        content_data.set_id(&player_content);
        player.contentdata = Some(content_data);
    }
}

fn update_instance_scores(
    scores: &mut HashMap<String, i32>,
    days_since_epoch: i32,
    start_objective: &str,
    max_days: i32,
    additional_objectives_to_reset: &[&str],
) {
    if let Some(start) = scores.get(start_objective) {
        if *start != i32::MAX && days_since_epoch < *start {
            eprintln!(
                "Got dungeon {} start {} which is in the future! Current days since epoch: {}",
                start_objective, *start, days_since_epoch
            );
        } else if *start == i32::MAX || days_since_epoch - *start >= max_days {
            /* Reset all specified objectives on expiration */
            scores.insert(start_objective.to_string(), 0);
            for additional_objective in additional_objectives_to_reset {
                scores.insert(additional_objective.to_string(), 0);
            }
        }
    }
}

#[allow(non_snake_case)]
fn fix_total_level(scores: &mut HashMap<String, i32>) {
    let Quest03 = *scores.get("Quest03").unwrap_or(&0);
    let White = *scores.get("White").unwrap_or(&0);
    let Magenta = *scores.get("Magenta").unwrap_or(&0);
    let Yellow = *scores.get("Yellow").unwrap_or(&0);
    let Lime = *scores.get("Lime").unwrap_or(&0);
    let LightGray = *scores.get("LightGray").unwrap_or(&0);
    let Cyan = *scores.get("Cyan").unwrap_or(&0);
    let CorrectedLevel = 3
        + if Quest03 == 21 { 1 } else { 0 }
        + if White > 0 { 1 } else { 0 }
        + if Magenta > 0 { 1 } else { 0 }
        + if Yellow > 0 { 1 } else { 0 }
        + if Lime > 0 { 1 } else { 0 }
        + if Cyan > 0 { 1 } else { 0 }
        + if LightGray > 0 { 1 } else { 0 };

    scores.insert("TotalLevel".to_string(), CorrectedLevel);
}

fn update_player_scores(con: &mut redis::Connection, player: &mut Player, days_since_epoch: i32) {
    /*
        all of these scores are 100% unused
     */
    let scores_to_remove = HashSet::from([
        // "DFSFinished",
        // "DVFinished",
        // "DSRFinished", // all five of these are used for mechs and should really be condensed into one "StrikeChests"
        // "DPSFinished",
        // "DMASFinished",
        "DFSAccess",
        "DFSStartDate", // remove from base->functions/lobbies/abandon/sanctum
        "DVAccess",
        "AzacorAccess",
        "DBMAccess",
        "DSRAccess",
        "DPSAccess",
        "DMASAccess",
        "GodsporeAccess",
        "Marketbanned", // wrong scoreboard, correct is MarketBanned
        "DS1Access", // legacy sanctum i think? only use is `datapacks/valley/data/monumenta/functions/lobbies/instances_remaining` and `[...]/instances_remaining_continued_1`
    ]);

    let score_types_access = HashMap::from([
        ("Access", "Instance"),
        ("Finished", "Lootroom"), // "lootroom" misleading for willows, reverie, forum, etc... oh well
    ]);

    let score_types_startdate = HashMap::from([
        ("StartDate", "StartDate"),
        ("LastVisit", "LastVisit"),
        ("Type", "Type"), // want to change this but idk what to change to
    ]);
    
    let dungeon_codes_access = HashMap::from([
        ("Tutorial", "T"),
        ("Labs", "0"),
        ("White", "1"),
        ("Orange", "2"),
        ("Magenta", "3"),
        ("LightBlue", "4"),
        ("Yellow", "5"),
        ("Willows", "B1"),
        ("Reverie", "C"),
        ("Corridors", "R"),
        
        ("Lime", "6"),
        ("Pink", "7"),
        ("Gray", "8"),
        ("LightGray", "9"),
        ("Cyan", "10"),
        ("Purple", "11"),
        ("Teal", "TL"),
        ("Shifting", "RL2"),
        ("Forum", "FF"),
        ("Rush", "RD"),
        ("Depths", "D"), // it's D and not DD, so it ends up as DDAccess

        ("Blue", "12"),
        ("Brown", "13"),
        ("Indigo", "I"),
        ("SKT", "SKT"), // lol
        ("Gallery", "G"),
        ("Zenith", "CZ"),
        ("Hexfall", "HF"),
        ("Fortune", "WF"),
    ]);
    
    let dungeon_codes_startdate = HashMap::from([
        ("Willows", "BW"),
        ("Reverie", "MR"),
        ("Shifting", "CS"),
    ]);

    let other_score_replacements = HashMap::from([
        ("CurrentPlot", "InstancePlayerplots"),
        ("Guild", "InstanceGuildplots"),
    ]);
    
    /* Reset dungeon scores if their StartDate is more than old enough for them to expire */
    // TODO Once every player has content data set, and it no longer gets cleared, the shard check can be removed.
    // That will allow parallel compute again.
    let player_shard: String = match player.get_shard("play", con) {
        Ok(shard) => {shard},
        _ => {"uhoh".to_string()}, // TODO Need to figure out an actual solution for this here
    };
    let base_shard: String = get_base_name(&player_shard).unwrap_or(player_shard.clone());
    for instance_mapping in INSTANCES {
        update_instance(&instance_mapping, player, &base_shard, days_since_epoch);
    }

    if let Some(scores) = &mut player.scores {
        for objective in scores_to_remove {
            scores.remove(objective);
        }

        for (dungeon, access_code) in dungeon_codes_access {
            for (score_type_old, score_type_new) in &score_types_access {
                let old_objective = format!("D{}{}", access_code, score_type_old);
                let new_objective = format!("{}{}", score_type_new, dungeon);
                let score = scores.remove(&old_objective);
                if let Some(score) = score {
                    scores.insert(new_objective, score);
                }
            }

            let &start_date_code = dungeon_codes_startdate.get(dungeon).unwrap_or(&access_code);
            for (score_type_old, score_type_new) in &score_types_startdate {
                let old_objective = format!("D{}{}", start_date_code, score_type_old);
                let new_objective = format!("{}{}", score_type_new, dungeon);
                let score = scores.remove(&old_objective);
                if let Some(score) = score {
                    scores.insert(new_objective, score);
                }
            }
        }

        for (old_objective, new_objective) in other_score_replacements {
            let score = scores.remove(old_objective);
            if let Some(score) = score {
                scores.insert(new_objective.parse().unwrap(), score);
            }
        }

        /* DelveDungeon score also resets as if it was a dungeon score */
        update_instance_scores(scores, days_since_epoch, "DelveStartDate", 28, &["DelveDungeon"]);

        /* These scores are always reset to 0 */
        // Sanctum & Verdant
        scores.remove("R1Access"); // we're getting rid of this score entirely
        scores.remove("InstanceSanctum");
        scores.remove("InstanceAzacor");
        scores.remove("InstanceVerdant");
        scores.remove("InstanceSnowSpirit");
        scores.remove("InstanceKoal");
        // Remorse & Mist
        scores.remove("R2Access");
        scores.remove("InstanceMist");
        scores.remove("InstanceRemorse");

        fix_total_level(scores);
    }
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

    if args.len() != 3 {
        usage();
        return Ok(());
    }

    args.remove(0);

    let redis_uri = args.remove(0);
    let client = redis::Client::open(redis_uri)?;
    let mut con: redis::Connection = client.get_connection()?;

    // Get the path to the project_epic directory
    let basedir = args.remove(0);
    let basedir = Path::new(&basedir);
    if !basedir.is_dir() {
        bail!("Supplied input directory does not exist");
    }
    let basedirpath = basedir.to_str().unwrap();

    let start = Utc::now().time(); // START

    // TODO: Argument for num threads
    rayon::ThreadPoolBuilder::new().num_threads(0).build_global()?;

    let end = Utc::now().time(); // STOP
    println!("Created thread pool in {} milliseconds", (end - start).num_milliseconds());

    let start = Utc::now().time(); // START

    /* Enumerate all the UUIDs by looking at the core playerdata folder */
    let uuids: HashSet<Uuid> = fs::read_dir(Path::new(&basedir).join("playerdata"))?
        .filter_map(|entry| entry.ok())
        .filter(|path| path.path().extension().unwrap() == "dat")
        .map(|path| Uuid::parse_str(path.path().file_stem().unwrap().to_str().unwrap()).unwrap())
        .collect();

    let end = Utc::now().time(); // STOP
    println!("Loaded {} uuids in {} milliseconds", uuids.len(), (end - start).num_milliseconds());

    let start = Utc::now().time(); // START
    let days_since_epoch: i32 = (Utc::now() - Utc.timestamp_nanos(0)).num_days() as i32;

    // TODO This can be par_iter() again once the call to redis for the players' shards is removed
    uuids.iter().for_each(|uuid| {
        let mut player = Player::new(*uuid);
        player.load_dir(basedirpath).unwrap();

        player.update_history("Weekly update");
        update_player_scores(&mut con, &mut player, days_since_epoch);

        /* Remove all the per-shard data */
        if let Some(sharddata) = &mut player.sharddata {
            sharddata.clear();
        }

        /* Update plugin data */
        /* This is no longer used but likely to be useful in the future */
        /*
        if let Some(mut plugindata) = player.plugindata {
            for (key, value) in plugindata.iter_mut() {
                /* Update graves with the R1/R2 rename */
                if key == "MonumentaGravesV2" {
                    if let serde_json::value::Value::Object(obj) = value {
                        for (key, value) in obj.iter_mut() {
                            if key == "graves" {
                                // Example only, this code no longer works
                                // for entry in value.as_array_mut().unwrap() {
                                //     let entry = entry.as_object_mut().unwrap();
                                //     entry.insert("world".to_owned(), json!(update_world(entry.get("world").unwrap().as_str().unwrap())));
                                // }
                            } else if key == "thrown_items" {
                                // Example

                            } else {
                                println!("GOT UNKNOWN MonumentaGravesV2 KEY: {:?}", key);
                            }
                        }
                    }
                }
            }
            player.plugindata = Some(plugindata);
        }
        */

        player.save_dir(basedirpath).unwrap();
    });

    let end = Utc::now().time(); // STOP
    println!("Updated {} players in {} milliseconds", uuids.len(), (end - start).num_milliseconds());

    Ok(())
}
