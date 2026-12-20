use numpy::{PyReadonlyArray2, PyUntypedArrayMethods};
use pyo3::{exceptions::PyValueError, prelude::*};
use std::collections::HashSet;

#[derive(FromPyObject)]
struct Settings {
    highlight_max: usize,
    bonus_time: f64,
    bonus_person_cap: f64,
    bonus_person: f64,
    bonus_orientation: f64,
    pick_sim_cap: f64,
}

struct Photo {
    score: f64,
    portrait: bool,
    chunk: usize,
    people: Vec<usize>,
}

#[derive(Default)]
struct Selection {
    picks: Vec<usize>,
    chunks: HashSet<usize>,
    shown: HashSet<usize>,
    portraits: usize,
}

impl Selection {
    fn take(&mut self, index: usize, photo: &Photo) {
        self.picks.push(index);
        self.chunks.insert(photo.chunk);
        self.shown.extend(&photo.people);
        self.portraits += usize::from(photo.portrait);
    }

    fn best(
        &self,
        pool: &[usize],
        photos: &[Photo],
        cfg: &Settings,
        portrait_share: f64,
        extra: bool,
    ) -> Option<usize> {
        let share = self.portraits as f64 / self.picks.len().max(1) as f64;
        let mut best = None;
        let mut best_key = (0, f64::NEG_INFINITY);
        for &i in pool {
            let photo = &photos[i];
            let unseen = photo
                .people
                .iter()
                .filter(|p| !self.shown.contains(*p))
                .count();
            let key = if extra {
                if unseen == 0 {
                    continue;
                }
                (unseen, photo.score)
            } else {
                let mut score = photo.score;
                if !self.chunks.contains(&photo.chunk) {
                    score += cfg.bonus_time;
                }
                score += cfg.bonus_person_cap.min(cfg.bonus_person * unseen as f64);
                let want = if photo.portrait {
                    portrait_share - share
                } else {
                    (1.0 - portrait_share) - (1.0 - share)
                };
                (0, score + cfg.bonus_orientation * want.max(0.0))
            };
            // Python's max keeps the first candidate on ties.
            if best.is_none() || key > best_key {
                best = Some(i);
                best_key = key;
            }
        }
        best
    }
}

fn dot(a: &[f32], b: &[f32]) -> f64 {
    let mut lanes = [0f32; 16];
    let mut left = a.chunks_exact(16);
    let mut right = b.chunks_exact(16);
    for (x, y) in left.by_ref().zip(right.by_ref()) {
        for j in 0..16 {
            lanes[j] += x[j] * y[j];
        }
    }
    let tail = left
        .remainder()
        .iter()
        .zip(right.remainder())
        .map(|(x, y)| x * y);
    lanes.into_iter().chain(tail).sum::<f32>() as f64
}

type Input = (f64, bool, usize, Vec<usize>);

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn pick_highlights(
    py: Python<'_>,
    clips: PyReadonlyArray2<'_, f32>,
    rows: Vec<Input>,
    mut pool: Vec<usize>,
    forced: Vec<usize>,
    target: usize,
    cfg: Settings,
    exact_dot: Py<PyAny>,
) -> PyResult<Vec<usize>> {
    let n = rows.len();
    let width = clips.shape()[1];
    if clips.shape()[0] != n || width == 0 || pool.iter().chain(&forced).any(|&i| i >= n) {
        return Err(PyValueError::new_err(
            "Invalid highlight indices or vector dimensions",
        ));
    }
    if !clips.is_c_contiguous() {
        return Err(PyValueError::new_err("Highlight vectors must be row-major"));
    }
    let vectors = clips.as_slice()?.to_vec();
    let photos: Vec<_> = rows
        .into_iter()
        .map(|(score, portrait, chunk, people)| Photo {
            score,
            portrait,
            chunk,
            people,
        })
        .collect();

    py.detach(move || {
        let vector = |i: usize| &vectors[i * width..(i + 1) * width];
        let portrait_share = photos.iter().filter(|p| p.portrait).count() as f64 / n.max(1) as f64;
        let mut selected = Selection::default();
        let mut forced = forced.into_iter();
        loop {
            let extra = selected.picks.len() >= target;
            let next = if let Some(index) = forced.next() {
                index
            } else if extra && selected.picks.len() >= cfg.highlight_max {
                break;
            } else if let Some(index) = selected.best(&pool, &photos, &cfg, portrait_share, extra) {
                index
            } else {
                break;
            };
            selected.take(next, &photos[next]);
            if selected.picks.len() >= cfg.highlight_max && forced.len() == 0 {
                break;
            }

            // A rejected candidate stays too close for the rest of the greedy pass.
            let mut keep = 0;
            for j in 0..pool.len() {
                let i = pool[j];
                if i == next {
                    continue;
                }
                let mut sim = dot(vector(i), vector(next));
                // Use NumPy's accumulation order when rounding could flip a decision.
                if (sim - cfg.pick_sim_cap).abs() < 0.0001 {
                    sim = Python::attach(|py| exact_dot.call1(py, (i, next))?.extract::<f64>(py))?;
                }
                if sim <= cfg.pick_sim_cap {
                    pool[keep] = i;
                    keep += 1;
                }
            }
            pool.truncate(keep);
        }
        Ok(selected.picks)
    })
}

#[pymodule]
fn photoaura_engine(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(pick_highlights, module)?)
}
