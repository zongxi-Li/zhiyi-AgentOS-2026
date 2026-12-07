"""Install the inspection workload into an isolated rCore source copy."""
import argparse
from pathlib import Path


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--extended", action="store_true", help="compare seven waiting strategies")
options = parser.parse_args()
path = Path("user/src/bin/agent_scenario.rs")
source = path.read_text(encoding="utf-8")
entry = "        monitor(&mut agent)"
if source.count(entry) != 1:
    raise ValueError("Expected the stock agent_scenario monitor entry point")
workload = r'''
const INSPECTION_STATES: [&[u8]; 4] = [b"01:ready", b"02:alert", b"03:ready", b"04:alert"];

fn inspection_dispatches(a: &mut Agent) -> Outcome<u64> {
    field(a.call(GET_RESOURCE_USAGE, &[])?, 48)
}

fn inspection_worker(a: &mut Agent, target: u64, report: u64, id: usize,
                     method: usize, key: &str) -> Outcome<()> {
    match method {
        1 => events::watch(event_mask(FILE_CHANGED))?,
        2 => events::watch_file(target as usize)?,
        6 => events::watch(event_mask(MESSAGE_RECEIVED))?,
        _ => {}
    }
    let initial_dispatch = inspection_dispatches(a)?;
    let mut samples = Vec::new();
    for phase in 1..=INSPECTION_STATES.len() {
        let mut empty = 0;
        let mut unrelated = 0;
        let mut dropped = 0;
        let mut period = match method { 0 => 50, 3 | 5 => 10, 4 => 100, _ => 0 };
        let state = loop {
            if period > 0 {
                sleep(period);
                if method == 5 { period = (period * 2).min(100); }
            } else if method == 6 {
                let event = events::wait()?;
                dropped += event.dropped;
                assert_eq!(event.kind, MESSAGE_RECEIVED);
                assert_eq!(a.receive(100, None)?, [phase as u8]);
            } else {
                let event = events::wait()?;
                dropped += event.dropped;
                if event.source != target {
                    assert_eq!(method, 1);
                    unrelated += 1;
                    continue;
                }
            }
            let value = a.call(FS_READ, &[Number(target), Number(0), Number(8)])?;
            if value[1] == b'0' + phase as u8 {
                break value;
            }
            empty += 1;
        };
        let status = match &state[3..] {
            b"ready" => "healthy_",
            b"alert" => "escalate",
            _ => panic!("unknown input state"),
        };
        let version = core::str::from_utf8(&state[..2]).expect("invalid version");
        let body = format!("worker={id:02} version={version} status={status}");
        a.call(FS_WRITE, &[Number(report), Number(0), Bytes(body.as_bytes())])?;
        samples.push((get_time(), empty, unrelated, dropped));
    }
    let dispatches = inspection_dispatches(a)? - initial_dispatch;
    // Defer serial output until the measurement window has closed for the other workers.
    sleep(300);
    for (step, (completed, empty, unrelated, dropped)) in samples.into_iter().enumerate() {
        let phase = step + 1;
        user_lib::print!("{}", format!("INSPECT_REPORT {key} worker={id} phase={phase} completed={completed} empty={empty} unrelated={unrelated} dropped={dropped}\n"));
    }
    user_lib::print!("{}", format!("INSPECT_WORKER {key} worker={id} dispatches={dispatches}\n"));
    Ok(())
}

fn inspection_dispatcher(a: &mut Agent, targets: &[u64], peers: &[Peer], key: &str) -> Outcome<()> {
    events::watch(event_mask(FILE_CHANGED))?;
    let start = inspection_dispatches(a)?;
    let mut versions = vec![0u8; targets.len()];
    let mut forwarded = 0;
    let mut unrelated = 0;
    let mut dropped = 0;
    while forwarded < targets.len() * INSPECTION_STATES.len() {
        let event = events::wait()?;
        dropped += event.dropped;
        if let Some(id) = targets.iter().position(|&target| target == event.source) {
            versions[id] += 1;
            assert!(usize::from(versions[id]) <= INSPECTION_STATES.len());
            a.send(peers[id], 100, &[versions[id]])?;
            forwarded += 1;
        } else {
            unrelated += 1;
        }
    }
    let completed = get_time();
    let dispatches = inspection_dispatches(a)? - start;
    sleep(300);
    user_lib::print!("{}", format!("INSPECT_DISPATCHER {key} forwarded={forwarded} dispatches={dispatches} unrelated={unrelated} dropped={dropped} completed={completed}\n"));
    Ok(())
}

fn inspection_round(a: &mut Agent, targets: &[u64], reports: &[u64], noise_file: u64,
                    noise: usize, trial: usize, method: usize) -> Outcome<()> {
    let n = targets.len();
    let key = format!("n={n} noise={noise} trial={trial} method={method}");
    let mut children = Vec::new();
    let report_len = b"worker=00 version=01 status=healthy_".len() as u64;
    for (&target, &report) in targets.iter().zip(reports) {
        a.call(FS_WRITE, &[Number(target), Number(0), Bytes(b"00:ready")])?;
        a.call(FS_WRITE, &[Number(report), Number(0), Bytes(b"worker=00 version=00 status=pending_")])?;
    }
    for (id, (&target, &report)) in targets.iter().zip(reports).enumerate() {
        let pid = checked(fork())?;
        if pid == 0 {
            let result = inspection_worker(a, target, report, id, method, &key);
            if let Err(error) = result {
                println!("inspection worker failed: {} ({}, worker={})", error, key, id);
            }
            user_lib::exit(i32::from(result.is_err()));
        }
        children.push(pid);
    }
    let mut dispatcher = None;
    if method == 6 {
        let peers = children.iter().map(|&pid| a.peer(pid as u64)).collect::<Outcome<Vec<_>>>()?;
        let pid = checked(fork())?;
        if pid == 0 {
            let result = inspection_dispatcher(a, targets, &peers, &key);
            if let Err(error) = result {
                println!("inspection dispatcher failed: {} ({})", error, key);
            }
            user_lib::exit(i32::from(result.is_err()));
        }
        dispatcher = Some(pid);
    }
    if matches!(method, 1 | 2 | 6) {
        for &pid in children.iter().chain(dispatcher.iter()) {
            let mut info = AgentInfo::default();
            let deadline = get_time() + 2000;
            loop {
                checked(sys_agent_info(pid as usize, &mut info))?;
                if info.loop_state == 3 { break; }
                assert!(get_time() < deadline, "observer readiness timeout");
                sleep(5);
            }
        }
    }
    let began = get_time();
    let mut verified = 0;
    for (step, state) in INSPECTION_STATES.iter().enumerate() {
        let phase = step + 1;
        let idle_start = get_time() as usize;
        for pulse in 0..noise {
            let due = idle_start + (pulse + 1) * 240 / noise;
            sleep(due.saturating_sub(get_time() as usize));
            a.call(FS_WRITE, &[Number(noise_file), Number(0), Bytes(b"x")])?;
        }
        let due = idle_start + 300 + (trial * 13 + phase * 7) % 46;
        sleep(due.saturating_sub(get_time() as usize));
        let mut writes = Vec::new();
        for &target in targets {
            writes.push(get_time());
            a.call(FS_WRITE, &[Number(target), Number(0), Bytes(state)])?;
        }
        let mut pending: Vec<_> = (0..n).collect();
        let deadline = get_time() + 4000;
        while !pending.is_empty() {
            assert!(get_time() < deadline, "report timeout {key} phase={phase}, pending={pending:?}");
            let mut next = Vec::new();
            for id in pending {
                let status = if phase % 2 == 1 { "healthy_" } else { "escalate" };
                let expected = format!("worker={id:02} version={phase:02} status={status}");
                let result = a.call(FS_READ, &[Number(reports[id]), Number(0), Number(report_len)])?;
                if result == expected.as_bytes() {
                    verified += 1;
                } else {
                    next.push(id);
                }
            }
            pending = next;
            if !pending.is_empty() { sleep(10); }
        }
        for (id, written) in writes.into_iter().enumerate() {
            user_lib::print!("{}", format!("INSPECT_INPUT {key} worker={id} phase={phase} written={written}\n"));
        }
    }
    let duration = get_time() - began;
    for pid in children.into_iter().chain(dispatcher) {
        let mut code = 0;
        checked(waitpid(pid as usize, &mut code))?;
        assert_eq!(code, 0);
    }
    user_lib::print!("{}", format!("INSPECT_ROUND {key} verified={verified} duration={duration}\n"));
    Ok(())
}

fn inspection(a: &mut Agent) -> Outcome<()> {
    let mut targets = Vec::new();
    let mut reports = Vec::new();
    for id in 0..16 {
        targets.push(a.create(&format!("inspection_in_{id}"), b"status", b"inspection", b"00:ready")?);
        reports.push(a.create(&format!("inspection_out_{id}"), b"report", b"inspection",
                              b"worker=00 version=00 status=pending_")?);
    }
    let noise_file = a.create("inspection_noise", b"status", b"other", b"x")?;
    for n in [1, 4, 8, 16] {
        for trial in 0..INSPECTION_REPEATS {
            for load in 0..2 {
                let noise = [0, 20][(trial + load) % 2];
                for order in 0..INSPECTION_METHODS {
                    let method = INSPECTION_ORDER;
                    inspection_round(a, &targets[..n], &reports[..n], noise_file, noise, trial, method)?;
                }
            }
        }
    }
    Ok(())
}

'''
workload = workload.replace("INSPECTION_REPEATS", "4" if options.extended else "6")
workload = workload.replace("INSPECTION_METHODS", "7" if options.extended else "3")
workload = workload.replace(
    "INSPECTION_ORDER",
    "(trial * 2 + if trial % 2 == 0 { order } else { 6 - order }) % 7"
    if options.extended else "(trial + order) % 3",
)
anchor = source.index("fn benchmark(")
source = source[:anchor] + workload + source[anchor:]
path.write_text(source.replace(entry, "        inspection(&mut agent)"), encoding="utf-8")
