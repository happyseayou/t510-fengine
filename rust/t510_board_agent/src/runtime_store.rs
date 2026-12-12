//! Readers never acquire the MMIO lock. Writers publish complete snapshots.
use serde_json::Value;
use sha2::{Digest, Sha512};
use std::{
    fs::File,
    io::{self, ErrorKind, Read},
    os::unix::fs::FileExt,
    path::Path,
};

const SLOT: usize = 16384;
const SLOTS: u64 = 4096;
const FILTER: u64 = 32 * 1024 * 1024;

pub fn retired(path: &Path, id: &str) -> io::Result<bool> {
    let file = match File::open(path) {
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(false),
        result => result?,
    };
    if file.metadata()?.len() != FILTER {
        return Err(io::Error::new(
            ErrorKind::InvalidData,
            "invalid receipt filter",
        ));
    }
    for word in Sha512::digest(id.as_bytes()).chunks_exact(4) {
        let bit = u32::from_le_bytes(word.try_into().unwrap()) as u64 % (8 * FILTER);
        let mut byte = [0];
        file.read_exact_at(&mut byte, bit / 8)?;
        if byte[0] & (1 << (bit % 8)) == 0 {
            return Ok(false);
        }
    }
    Ok(true)
}

pub fn telemetry(path: &Path, since: u64) -> io::Result<Vec<Value>> {
    let mut file = File::open(path)?;
    file.lock_shared()?;
    let mut header = [0; 40];
    file.read_exact(&mut header)?;
    let last = u64::from_le_bytes(header[..8].try_into().unwrap());
    let invalid = || io::Error::new(ErrorKind::InvalidData, "inconsistent telemetry ring");
    let epoch = std::str::from_utf8(&header[8..]).map_err(|_| invalid())?;
    let mut rows = Vec::new();
    let mut slot = [0; SLOT];
    for index in since.max(last.saturating_sub(SLOTS))..last {
        file.read_exact_at(&mut slot, 40 + index % SLOTS * SLOT as u64)?;
        let len = u32::from_le_bytes(slot[..4].try_into().unwrap()) as usize;
        let row: Value = serde_json::from_slice(slot[4..].get(..len).ok_or_else(invalid)?)?;
        if row["sequence"] != index + 1 || row["epoch_id"] != epoch {
            return Err(invalid());
        }
        rows.push(row);
    }
    Ok(rows)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reads_only_new_slots_across_wrap() {
        let file = tempfile::NamedTempFile::new().unwrap();
        let f = file.as_file();
        f.set_len(40 + SLOTS * SLOT as u64).unwrap();
        let epoch = "0123456789abcdef0123456789abcdef";
        f.write_all_at(&(SLOTS + 1).to_le_bytes(), 0).unwrap();
        f.write_all_at(epoch.as_bytes(), 8).unwrap();
        for i in [SLOTS - 1, SLOTS] {
            let offset = 40 + i % SLOTS * SLOT as u64;
            let row = serde_json::json!({"sequence":i+1,"epoch_id":epoch}).to_string();
            f.write_all_at(&(row.len() as u32).to_le_bytes(), offset)
                .unwrap();
            f.write_all_at(row.as_bytes(), offset + 4).unwrap();
        }
        let rows = telemetry(file.path(), SLOTS - 1).unwrap();
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[1]["sequence"], SLOTS + 1);
        assert!(telemetry(file.path(), SLOTS + 1).unwrap().is_empty());
        assert!(telemetry(file.path(), 0).is_err());
    }
}
