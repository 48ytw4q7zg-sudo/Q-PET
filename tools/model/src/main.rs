//! Q-PET's own Cubism binary model exporter.
//!
//! Nothing is read: the puppet is built from the constants below. The
//! texture atlas is 1024x2048 with 33 tiles of 192x208, five per row, row
//! major from the top left, no padding. Tile 0 is the native idle tile,
//! tiles 1..32 are eight groups of four authored frames. There is one art
//! mesh per tile, and the only command argument is the destination `.moc3`.
//!
//! Deterministic: no clock, randomness, map order or environment feeds the
//! output, so the same source always writes the same bytes.

use std::path::Path;
use std::process::ExitCode;

use ayatsuri_format::model::{
    ArtMesh, Binding, BindingAxis, Canvas, Model, Parameter, Part, flags,
};
use ayatsuri_import::{ExportVersion, to_moc3};

// ---------------------------------------------------------------- atlas

const ATLAS_COLS: usize = 5;
const ATLAS_W: f32 = 1024.0;
const ATLAS_H: f32 = 2048.0;
const TILE_W: f32 = 192.0;
const TILE_H: f32 = 208.0;
const POSE_COUNT: usize = 33;

const CANVAS_W: f32 = 192.0;
const CANVAS_H: f32 = 208.0;
const ORIGIN_X: f32 = 96.0;
const ORIGIN_Y: f32 = 104.0;
const PIXELS_PER_UNIT: f32 = 104.0;

// ---------------------------------------------------------- parameters

const P_POSE: u32 = 0;
const P_ANGLE_X: u32 = 1;
const P_ANGLE_Y: u32 = 2;
const P_BREATH: u32 = 3;
const P_EYE_X: u32 = 4;
const P_EYE_Y: u32 = 5;
const P_TAIL: u32 = 6;

const ANGLE_KEYS: [f32; 3] = [-30.0, 0.0, 30.0];
const UNIT_KEYS: [f32; 3] = [-1.0, 0.0, 1.0];
const BREATH_KEYS: [f32; 2] = [0.0, 1.0];

// --------------------------------------------------------------- grid

/// Grid columns in tile pixels, even across the tile.
const COLS: [f32; 9] = [0.0, 24.0, 48.0, 72.0, 96.0, 120.0, 144.0, 168.0, 192.0];
/// Grid rows in tile pixels, closer together over the face where the gaze
/// control needs the resolution.
const ROWS: [f32; 13] = [
    0.0, 12.0, 24.0, 32.0, 40.0, 48.0, 56.0, 64.0, 80.0, 104.0, 136.0, 172.0, 208.0,
];

/// Where the eyes and the tail sit in a tile, in tile pixels. The atlas is
/// authored to this layout; these only bound how far a control reaches.
const EYE_Y: f32 = 44.0;
const EYE_X: [f32; 2] = [64.0, 128.0];
const TAIL_CENTRE: (f32, f32) = (160.0, 160.0);

// ------------------------------------------------------------ helpers

fn clamp01(v: f32) -> f32 {
    v.clamp(0.0, 1.0)
}

/// 1 at and below `full_below`, 0 at and above `zero_above`, smooth between.
fn fade(t: f32, full_below: f32, zero_above: f32) -> f32 {
    let x = clamp01((t - full_below) / (zero_above - full_below));
    1.0 - x * x * (3.0 - 2.0 * x)
}

/// A soft oval: 1 at the centre, 0 at and past the radii, smooth between.
fn oval(px: f32, py: f32, cx: f32, cy: f32, rx: f32, ry: f32) -> f32 {
    let dx = (px - cx) / rx;
    let dy = (py - cy) / ry;
    let d = (dx * dx + dy * dy).sqrt();
    let e = 1.0 - clamp01(d);
    e * e * (3.0 - 2.0 * e)
}

/// Tile pixel -> model unit (x right, y up, the stand centred).
fn unit(px: f32, py: f32) -> (f32, f32) {
    (
        (px - ORIGIN_X) / PIXELS_PER_UNIT,
        // The Cubism Core converts the emitted canvas Y axis to drawable Y-up.
        (py - ORIGIN_Y) / PIXELS_PER_UNIT,
    )
}

/// Tile pixel -> texture coordinate. Cubism's v is measured from the top.
fn uv(tile: usize, px: f32, py: f32) -> (f32, f32) {
    let col = (tile % ATLAS_COLS) as f32;
    let row = (tile / ATLAS_COLS) as f32;
    ((col * TILE_W + px) / ATLAS_W, (row * TILE_H + py) / ATLAS_H)
}

/// How far a pixel follows the head turn: all of the head, hair and ears,
/// fading through the legs, still at the feet.
fn head_weight(py: f32) -> f32 {
    fade(py, 110.0, 175.0)
}

/// How far a pixel follows the breath: the torso and what sits on it.
fn breath_weight(py: f32) -> f32 {
    fade(py, 150.0, 180.0)
}

/// The parameter values of one keyform. `angle_x` and `angle_y` are
/// normalised to -1..1, `breath` is 0..1, the rest -1..1.
#[derive(Clone, Copy)]
struct Pose {
    angle_x: f32,
    angle_y: f32,
    breath: f32,
    eye_x: f32,
    eye_y: f32,
    tail: f32,
}

/// Displacement of one tile pixel, in pixels, under `p`. Every channel is
/// zero at the default pose, so neutral art is drawn undistorted, and the
/// feet never move: every weight is 0 from row 180 down.
fn offset(px: f32, py: f32, p: Pose) -> (f32, f32) {
    let mut dx = 0.0;
    let mut dy = 0.0;

    // head turn: up to 5 px sideways, 2 px up and down, with a slight
    // shear so the crown travels further than the chin (no rotation)
    let head = head_weight(py);
    dx += 5.0 * p.angle_x * head;
    dy -= 2.0 * p.angle_y * head;
    dx += 1.0 * p.angle_x * head * ((110.0 - py) / 104.0);

    // breath: the torso lifts 1.2 px and widens up to 0.8 px at its edges
    let torso = breath_weight(py);
    dy -= 1.2 * p.breath * torso;
    dx += 0.8 * p.breath * torso * (px - ORIGIN_X) / ORIGIN_X;

    // gaze: each eye region slides up to 2 px sideways, 1.5 px vertically
    let eye =
        oval(px, py, EYE_X[0], EYE_Y, 28.0, 14.0).max(oval(px, py, EYE_X[1], EYE_Y, 28.0, 14.0));
    dx += 2.0 * p.eye_x * eye;
    dy -= 1.5 * p.eye_y * eye;

    // tail: up to 5 px at the tip, less toward the base
    let tail = oval(px, py, TAIL_CENTRE.0, TAIL_CENTRE.1, 36.0, 40.0);
    let along = clamp01((py - 120.0) / 88.0);
    dx += 5.0 * p.tail * tail * along;
    dy -= 2.0 * p.tail * tail;

    (dx, dy)
}

// ------------------------------------------------------------ model

fn parameter(id: &str, min: f32, max: f32, default: f32, decimals: i32) -> Parameter {
    Parameter {
        id: id.into(),
        min,
        max,
        default,
        repeat: false,
        decimals,
        blend_shape: false,
    }
}

fn parameters() -> Vec<Parameter> {
    vec![
        parameter("ParamPose", 0.0, 32.0, 0.0, 3),
        parameter("ParamAngleX", -30.0, 30.0, 0.0, 1),
        parameter("ParamAngleY", -30.0, 30.0, 0.0, 1),
        parameter("ParamBreath", 0.0, 1.0, 0.0, 2),
        parameter("ParamEyeBallX", -1.0, 1.0, 0.0, 2),
        parameter("ParamEyeBallY", -1.0, 1.0, 0.0, 2),
        parameter("ParamTail", -1.0, 1.0, 0.0, 2),
    ]
}

fn part() -> Part {
    Part {
        id: "Body".into(),
        parent_part: None,
        visible: true,
        enabled: true,
        binding: Binding::default(),
        draw_orders: vec![500.0],
        offscreen: None,
        blend_shapes: Vec::new(),
    }
}

fn axis(parameter: u32, keys: &[f32]) -> BindingAxis {
    BindingAxis {
        parameter,
        keys: keys.to_vec(),
    }
}

/// The pose values mesh `tile` is bound on: its own tile and, where they
/// exist, its two neighbours. No other pose ever shows this mesh.
fn pose_keys(tile: usize) -> Vec<f32> {
    let lo = tile.saturating_sub(1);
    let hi = (tile + 1).min(POSE_COUNT - 1);
    let mut keys = vec![0, POSE_COUNT - 1];
    keys.extend(lo..=hi);
    keys.sort_unstable();
    keys.dedup();
    keys.into_iter().map(|k| k as f32).collect()
}

/// Opacity of mesh `tile` at pose key `key`: 1 on its own tile, 0 one tile
/// away. A fractional pose therefore crossfades exactly two neighbours,
/// which hold the same place, and never shows a second offset character.
fn pose_opacity(tile: usize, key: f32) -> f32 {
    1.0 - clamp01((key - tile as f32).abs())
}

/// One keyform's parameter values for the binding axes (in order).
fn pose_values(angle_x: f32, angle_y: f32, breath: f32, eye: [f32; 3]) -> Pose {
    Pose {
        angle_x: angle_x / 30.0,
        angle_y: angle_y / 30.0,
        breath,
        eye_x: eye[0],
        eye_y: eye[1],
        tail: eye[2],
    }
}

/// Grid vertices as tile pixels, row by row.
fn grid_pixels() -> Vec<(f32, f32)> {
    ROWS.iter()
        .flat_map(|&py| COLS.iter().map(move |&px| (px, py)))
        .collect()
}

/// Build mesh `tile`: a grid over its tile, bound to the pose, the head
/// angles and the breath, plus (tile 0 only) the gaze and tail controls.
fn pose_mesh(tile: usize, cells: &[(f32, f32)]) -> ArtMesh {
    let neutral_only = tile == 0;

    // Binding order: the first axis varies fastest in the keyform pool, so
    // the loops below nest in this same order, outermost last.
    let pose = pose_keys(tile);
    let mut axes = vec![
        axis(P_POSE, &pose),
        axis(P_ANGLE_X, &ANGLE_KEYS),
        axis(P_ANGLE_Y, &ANGLE_KEYS),
        axis(P_BREATH, &BREATH_KEYS),
    ];
    if neutral_only {
        axes.push(axis(P_EYE_X, &UNIT_KEYS));
        axes.push(axis(P_EYE_Y, &UNIT_KEYS));
        axes.push(axis(P_TAIL, &UNIT_KEYS));
    }
    let binding = Binding {
        axes,
        curves: Vec::new(),
    };

    // shared for every keyform
    let mut uvs = Vec::with_capacity(cells.len() * 2);
    for &(px, py) in cells {
        let (u, v) = uv(tile, px, py);
        uvs.push(u);
        uvs.push(v);
    }
    let nc = COLS.len();
    let mut indices = Vec::new();
    for r in 0..ROWS.len() - 1 {
        for c in 0..nc - 1 {
            let a = (r * nc + c) as u16;
            let b = a + 1;
            let d = a + nc as u16;
            let e = d + 1;
            indices.extend_from_slice(&[a, b, e, a, e, d]);
        }
    }

    // keyforms: pose fastest, then AngleX, AngleY, breath, and on tile 0
    // EyeBallX, EyeBallY, Tail slowest
    // order: tail slowest, then EyeBallY, EyeBallX fastest
    let extra_sets: Vec<[f32; 3]> = if neutral_only {
        let mut sets = Vec::with_capacity(27);
        for &tail in &UNIT_KEYS {
            for &eye_y in &UNIT_KEYS {
                for &eye_x in &UNIT_KEYS {
                    sets.push([eye_x, eye_y, tail]);
                }
            }
        }
        sets
    } else {
        vec![[0.0, 0.0, 0.0]]
    };
    let mut positions = Vec::new();
    let mut opacities = Vec::new();
    let mut draw_orders = Vec::new();
    for extra in &extra_sets {
        for &breath in &BREATH_KEYS {
            for &angle_y in &ANGLE_KEYS {
                for &angle_x in &ANGLE_KEYS {
                    for &key in &pose {
                        let p = pose_values(angle_x, angle_y, breath, *extra);
                        for &(px, py) in cells {
                            let (ox, oy) = offset(px, py, p);
                            let (ux, uy) = unit(px + ox, py + oy);
                            positions.push(ux);
                            positions.push(uy);
                        }
                        opacities.push(pose_opacity(tile, key));
                        draw_orders.push(500.0);
                    }
                }
            }
        }
    }
    let keyforms = binding.keyform_count();
    debug_assert_eq!(opacities.len(), keyforms);
    debug_assert_eq!(positions.len(), keyforms * cells.len() * 2);

    ArtMesh {
        id: format!("Pose{tile:02}"),
        parent_part: Some(0),
        parent_deformer: None,
        visible: true,
        enabled: true,
        texture: 0,
        flags: flags::DOUBLE_SIDED,
        blend: Default::default(),
        vertex_count: cells.len() as u32,
        uvs,
        indices,
        masks: Vec::new(),
        binding,
        opacities,
        draw_orders,
        positions,
        blend_shapes: Vec::new(),
        clip_group: None,
        clip_inherit: false,
        multiply: Vec::new(),
        screen: Vec::new(),
        skin: None,
    }
}

/// The whole puppet.
pub fn build_model() -> Model {
    let cells = grid_pixels();
    let mut model = Model::new();
    model.canvas = Canvas {
        pixels_per_unit: PIXELS_PER_UNIT,
        origin_x: ORIGIN_X,
        origin_y: ORIGIN_Y,
        width: CANVAS_W,
        height: CANVAS_H,
    };
    model.parameters = parameters();
    model.parts.push(part());
    model.art_meshes = (0..POSE_COUNT)
        .map(|tile| pose_mesh(tile, &cells))
        .collect();
    model
}

/// The puppet as a moc3 of Cubism 4.2, the revision current runtimes read.
pub fn export_moc3() -> Result<Vec<u8>, ayatsuri_import::ImportError> {
    to_moc3(&build_model(), ExportVersion::V4_02)
}

fn main() -> ExitCode {
    let Some(destination) = std::env::args().nth(1) else {
        eprintln!("usage: qpet-rig-export <destination.moc3>");
        return ExitCode::from(2);
    };
    if !Path::new(&destination).is_absolute() && destination.starts_with('-') {
        eprintln!("usage: qpet-rig-export <destination.moc3>");
        return ExitCode::from(2);
    }
    let bytes = match export_moc3() {
        Ok(bytes) => bytes,
        Err(e) => {
            eprintln!("export failed: {e}");
            return ExitCode::from(1);
        }
    };
    if let Err(e) = std::fs::write(&destination, bytes) {
        eprintln!("write {destination} failed: {e}");
        return ExitCode::from(1);
    }
    ExitCode::SUCCESS
}
