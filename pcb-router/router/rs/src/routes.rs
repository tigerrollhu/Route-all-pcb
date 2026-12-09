//! `*.routes` reader/writer (FORMAT.md §2). Owner: B.
use crate::board::{LayerId, NetId, SpanId};
use crate::geom::{BBox, Pt};
use std::fmt::Write as _;

pub const ROUTES_MAJOR: i64 = 1;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Track {
    pub net: NetId,
    pub layer: LayerId,
    /// profile id, -1 for foreign/human copper
    pub pid: i32,
    pub width: i64,
    /// "-" or letters F (fixed pre-route), N (neck-down), H (human copper)
    pub flags: String,
    pub a: Pt,
    pub b: Pt,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Via {
    pub net: NetId,
    pub span: SpanId,
    pub p: Pt,
    pub dia: i64,
    pub drill: i64,
    pub flags: String,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Routes {
    /// FNV-1a 64 of the board.pcbr these routes belong to
    pub source: u64,
    pub stage: String,
    pub tracks: Vec<Track>,
    pub vias: Vec<Via>,
    pub open: Vec<(NetId, String)>,
    pub stats: Vec<(String, String)>,
    /// `VFLASH <vi> <layerset>`: via `vi` (index in `vias`) has copper only on these layers (human vias with
    /// unused layers removed; FORMAT.md Change 2026-11-14b item 13). Vias not listed are flashed on every span layer.
    pub vflash: Vec<(usize, u64)>,
    /// `ARC <t0> <n> <xm> <ym>`: tracks t0..t0+n-1 are the chords of one human arc through their end points and the
    /// arc's mid point (FORMAT.md Change 2026-11-14b item 15); length.rs counts the true arc length.
    pub arcs: Vec<(usize, usize, Pt)>,
    /// `LOPEN <layer> <region>`: a logged opening of a reserve plane (LAYERS_MERGED.md 1.5 "Record"; layer rule P3).
    /// `region` = `x0,y0,x1,y1` (closed box, nm) or `-` for the whole layer; one record per box. Signal tracks
    /// inside one are not a checker relation-1 conflict. Written by the stage that opens the plane (P5, P6).
    pub lopen: Vec<(LayerId, Option<BBox>)>,
}

/// Layer set token of FORMAT.md §0 (`*` all, `-` none, comma list) without a layer count.
pub fn parse_layerset(tok: &str) -> Option<u64> {
    match tok {
        "*" => Some(u64::MAX),
        "-" => Some(0),
        _ => {
            let mut m = 0u64;
            for p in tok.split(',') {
                let l: u32 = p.parse().ok()?;
                if l >= 64 {
                    return None;
                }
                m |= 1u64 << l;
            }
            Some(m)
        }
    }
}

pub fn layerset_text(m: u64) -> String {
    if m == u64::MAX {
        return "*".into();
    }
    if m == 0 {
        return "-".into();
    }
    (0..64).filter(|l| m >> l & 1 == 1).map(|l| l.to_string()).collect::<Vec<_>>().join(",")
}

/// 0/45/90 degree test of FORMAT.md §2.
#[inline]
pub fn is_octilinear(a: Pt, b: Pt) -> bool {
    let dx = (b.x - a.x).abs();
    let dy = (b.y - a.y).abs();
    (dx == 0 || dy == 0 || dx == dy) && (dx | dy) != 0
}

impl Routes {
    pub fn new(source: u64, stage: &str) -> Routes {
        Routes { source, stage: stage.to_string(), ..Default::default() }
    }

    pub fn stat(&mut self, k: &str, v: impl ToString) {
        self.stats.push((k.to_string(), v.to_string()));
    }

    pub fn to_text(&self) -> String {
        let mut s = String::with_capacity(64 * (self.tracks.len() + self.vias.len()) + 128);
        let _ = writeln!(s, "PCBR-ROUTES {}", ROUTES_MAJOR);
        let _ = writeln!(s, "SOURCE {:016x}", self.source);
        let _ = writeln!(s, "STAGE {}", if self.stage.is_empty() { "-" } else { &self.stage });
        for t in &self.tracks {
            let f = if t.flags.is_empty() { "-" } else { &t.flags };
            let _ = writeln!(s, "T {} {} {} {} {} {} {} {} {}", t.net, t.layer, t.pid, t.width, f, t.a.x, t.a.y, t.b.x, t.b.y);
        }
        for v in &self.vias {
            let f = if v.flags.is_empty() { "-" } else { &v.flags };
            let _ = writeln!(s, "V {} {} {} {} {} {} {}", v.net, v.span, v.p.x, v.p.y, v.dia, v.drill, f);
        }
        for (t0, n, m) in &self.arcs {
            let _ = writeln!(s, "ARC {} {} {} {}", t0, n, m.x, m.y);
        }
        for (vi, m) in &self.vflash {
            let _ = writeln!(s, "VFLASH {} {}", vi, layerset_text(*m));
        }
        for (l, r) in &self.lopen {
            match r {
                Some(b) => {
                    let _ = writeln!(s, "LOPEN {} {},{},{},{}", l, b.x0, b.y0, b.x1, b.y1);
                }
                None => {
                    let _ = writeln!(s, "LOPEN {} -", l);
                }
            }
        }
        for (n, r) in &self.open {
            let _ = writeln!(s, "OPEN {} {}", n, if r.is_empty() { "-" } else { r });
        }
        for (k, v) in &self.stats {
            let _ = writeln!(s, "STAT {} {}", k, v);
        }
        s.push_str("END\n");
        s
    }

    pub fn write(&self, path: &str) -> Result<(), String> {
        std::fs::write(path, self.to_text()).map_err(|e| format!("{}: {}", path, e))
    }

    pub fn read(path: &str) -> Result<Routes, String> {
        let text = std::fs::read_to_string(path).map_err(|e| format!("{}: {}", path, e))?;
        Routes::parse(&text)
    }

    pub fn parse(text: &str) -> Result<Routes, String> {
        let mut r = Routes::default();
        let mut header = false;
        let mut end = false;
        for (ln, raw) in text.lines().enumerate() {
            let line = raw.trim();
            if line.is_empty() || line.starts_with('#') {
                continue;
            }
            let t: Vec<&str> = line.split_ascii_whitespace().collect();
            let bad = |m: &str| format!("routes line {}: {}: {}", ln + 1, m, line);
            let int = |i: usize| -> Result<i64, String> {
                t.get(i).ok_or_else(|| bad("missing field"))?.parse::<i64>().map_err(|_| bad("bad integer"))
            };
            if !header {
                if t[0] != "PCBR-ROUTES" {
                    return Err(bad("first record must be PCBR-ROUTES"));
                }
                if int(1)? != ROUTES_MAJOR {
                    return Err(bad("unsupported routes major version"));
                }
                header = true;
                continue;
            }
            if end {
                return Err(bad("content after END"));
            }
            match t[0] {
                "SOURCE" => {
                    r.source = u64::from_str_radix(t.get(1).ok_or_else(|| bad("missing hash"))?, 16).unwrap_or(0);
                }
                "STAGE" => r.stage = t.get(1).unwrap_or(&"-").to_string(),
                "T" => {
                    let a = Pt::new(int(6)?, int(7)?);
                    let b = Pt::new(int(8)?, int(9)?);
                    let flags = t.get(5).ok_or_else(|| bad("missing flags"))?;
                    // human copper (flag H) may be any-angle; ours must be octilinear
                    if a == b || (!is_octilinear(a, b) && !flags.contains('H')) {
                        return Err(bad("track not octilinear or zero length"));
                    }
                    r.tracks.push(Track {
                        net: int(1)? as NetId,
                        layer: int(2)? as LayerId,
                        pid: int(3)? as i32,
                        width: int(4)?,
                        flags: t[5].to_string(),
                        a,
                        b,
                    });
                }
                "V" => r.vias.push(Via {
                    net: int(1)? as NetId,
                    span: int(2)? as SpanId,
                    p: Pt::new(int(3)?, int(4)?),
                    dia: int(5)?,
                    drill: int(6)?,
                    flags: t.get(7).unwrap_or(&"-").to_string(),
                }),
                "ARC" => r.arcs.push((int(1)? as usize, int(2)? as usize, Pt::new(int(3)?, int(4)?))),
                "VFLASH" => {
                    let vi = int(1)? as usize;
                    let m = parse_layerset(t.get(2).ok_or_else(|| bad("missing layer set"))?).ok_or_else(|| bad("bad layer set"))?;
                    r.vflash.push((vi, m));
                }
                "LOPEN" => {
                    let l = int(1)? as LayerId;
                    let rt = *t.get(2).ok_or_else(|| bad("missing region"))?;
                    let reg = if rt == "-" {
                        None
                    } else {
                        let v: Vec<i64> = rt.split(',').map(|x| x.parse::<i64>()).collect::<Result<_, _>>().map_err(|_| bad("bad region"))?;
                        if v.len() != 4 || v[0] > v[2] || v[1] > v[3] {
                            return Err(bad("bad region"));
                        }
                        Some(BBox { x0: v[0], y0: v[1], x1: v[2], y1: v[3] })
                    };
                    r.lopen.push((l, reg));
                }
                "OPEN" => r.open.push((int(1)? as NetId, t.get(2).unwrap_or(&"-").to_string())),
                "STAT" => r.stats.push((t.get(1).unwrap_or(&"-").to_string(), t.get(2).unwrap_or(&"-").to_string())),
                "END" => end = true,
                _ => {}
            }
        }
        if !end {
            return Err("truncated routes file (no END)".into());
        }
        Ok(r)
    }
}
