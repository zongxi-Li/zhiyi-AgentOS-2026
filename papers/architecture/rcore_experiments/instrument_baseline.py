from pathlib import Path
p=Path("abi/agent_runtime.rs")
s=p.read_text()
assert "BENCH_SCAN_QUERY" not in s
p.write_text(s+"\n// Measurement-only alternative to QUERY_FILE.\npub const BENCH_SCAN_QUERY: u32 = 90;\n")
p=Path("os/src/agent_fs.rs")
s=p.read_text()
start=s.index("    tool(\n        QUERY_FILE,")
end=s.index("    tool(",start+5)
block=s[start:end]
s=s[:start]+block.replace("        query,","        query::<true>,")+block.replace("QUERY_FILE","BENCH_SCAN_QUERY").replace('"query_file"','"benchmark_scan_query"').replace("        query,","        query::<false>,")+s[end:]
s=s.replace("page(caller, cap, args, &[], out)","page::<true>(caller, cap, args, &[], out)")
s=s.replace("fn query(","fn query<const INDEXED: bool>(")
s=s.replace("page(caller, cap, args, &filters[..count], out)","page::<INDEXED>(caller, cap, args, &filters[..count], out)")
s=s.replace("fn page(","fn page<const INDEXED: bool>(")
a=s.index("        for key in owner_key")
b=s.index("        let header",a)
s=s[:a]+"        if INDEXED {\n"+''.join('    '+line if line.strip() else line for line in s[a:b].splitlines(keepends=True))+"        }\n"+s[b:]
s=s.replace("        let more = match &access {","        let row_count = cat.rows.len();\n        let more = match &access {",1)
s=s.replace("            Scope::Owner(_) => ranges[..count]","            Scope::Owner(_) if !INDEXED => ((after.saturating_add(1))..=row_count).any(&mut visit),\n            Scope::Owner(_) => ranges[..count]",1)
p.write_text(s)
p=Path("user/src/bin/agent_scenario.rs")
s=p.read_text()
a=s.index("fn benchmark(")
b=s.index("fn lease_test(",a)
s=s[:a]+'''fn measure_search(a: &mut Agent, method: usize, filters: &[u8], tag: &[u8]) -> Outcome<Vec<u64>> {
    let mut found = Vec::new();
    let mut after = 0;
    loop {
        let page = if method == 0 {
            a.call(FS_LIST, &[Number(after), Number(8)])?
        } else {
            let id = if method == 1 { BENCH_SCAN_QUERY } else { QUERY_FILE };
            a.call(id, &[Number(after), Number(8), Bytes(filters)])?
        };
        let next = field(page, 0)?;
        for row in page[16..].chunks_exact(FILE_ROW_SIZE) {
            if method != 0
                || (&row[96..96 + row[58] as usize] == b"report"
                    && row[120..120 + row[59] as usize].split(|&byte| byte == b',').any(|value| value == tag))
            {
                found.push(field(row, 0)?);
            }
        }
        if next == 0 { break; }
        assert!(next > after);
        after = next;
    }
    Ok(found)
}

fn benchmark(a: &mut Agent) -> Outcome<()> {
    let mut count = 0;
    for size in [32, 64, 128, 192, 256, 320, 384, 448, 512, 576, 640, 704, 768, 832, 896, 960, 1024] {
        while count < size {
            let tags: &[u8] = if count == 0 { b"target,cohort" }
                else if count % 8 == 0 { b"cohort" } else { b"background" };
            a.create(&format!("record_{count}"), b"report", tags, b"benchmark entry")?;
            count += 1;
        }
        for (workload, tag, expected_count) in [
            ("single", &b"target"[..], 1),
            ("cohort", &b"cohort"[..], size / 8),
        ] {
            let mut filter_tlv = Vec::new();
            filter(&mut filter_tlv, FS_TYPE, b"report");
            filter(&mut filter_tlv, FS_TAGS, tag);
            let expected = measure_search(a, 0, &filter_tlv, tag)?;
            assert_eq!(expected.len(), expected_count);
            for method in 1..3 {
                assert_eq!(expected, measure_search(a, method, &filter_tlv, tag)?);
            }
            for batch in 0..6 {
                for offset in 0..3 {
                    let method = (offset + batch) % 3;
                    let start = get_time();
                    for _ in 0..20 {
                        assert_eq!(expected, measure_search(a, method, &filter_tlv, tag)?);
                    }
                    let method = ["paged", "scan", "indexed"][method];
                    println!("BASELINE size={} workload={} matches={} batch={} method={} rounds=20 elapsed_ms={}",
                        size, workload, expected_count, batch, method, get_time() - start);
                }
            }
        }
    }
    Ok(())
}

'''+s[b:]
p.write_text(s)
