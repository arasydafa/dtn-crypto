# Real-World Contact Traces

The simulator can replay recorded human encounters instead of random contacts. This page lists the supported public datasets, how to fetch them, what the results look like, and, importantly, **what these results can and cannot tell you**.

## Fetching the data

The datasets come from the [SocioPatterns](https://www.sociopatterns.org) collaboration. They are third-party data under Creative Commons licences (non-commercial; see each dataset page), so they are **not** stored in this repository. Fetch them yourself:

```bash
python scripts/fetch_real_traces.py            # all datasets, about 1.3 MB, into the git-ignored data/ folder
python scripts/fetch_real_traces.py --list
python scripts/fetch_real_traces.py hospital   # only names containing "hospital"
```

The script prints the citation for each dataset. If you publish results, **cite those papers** and acknowledge the SocioPatterns collaboration.

| File | Setting | Hosts | Contacts¹ | Span |
|---|---|---|---|---|
| `ht2009_contact_list.dat.gz` | ACM Hypertext 2009 conference | 113 | 9,865 | 59 h |
| `hospital_lyon_contacts.dat.gz` | Hospital ward, Lyon | 75 | 14,037 | 96 h |
| `workplace_InVS_tij.dat.zip` | Office building | 92 | 4,592 | 274 h |
| `primaryschool.csv.gz` | Primary school | 242 | 77,521 | 32 h |
| `HighSchool2013_proximity_net.csv.gz` | High school, Marseilles | 327 | 67,613 | 101 h |

¹ After merging consecutive 20 s slots of a pair into one contact (the raw files have one row per slot).

All five are in the `snapshots` format (`t i j [extra columns]`: *i* and *j* were in contact during the 20 s slot ending at *t*). The format is detected automatically, `.gz` and `.zip` are read directly, and the parser is checked against the raw files (total contact time equals slots × 20 s, no overlapping contacts per pair).

```bash
python run_simulation.py --contact-trace data/ht2009_contact_list.dat.gz \
    --duration 212400 --message-rate 1 --compare --runs 10
```

## Example result: Hypertext 2009 (59 h, 113 nodes)

Disaster-scenario defaults (see the caveats), 1 message per minute across the network, 10 paired seeds, mean ± 95% confidence interval:

| Router | Delivery ratio | Avg latency (s) | Transfers | Overhead ratio² |
|---|---|---|---|---|
| Epidemic | 0.087 ± 0.003 | 26,810 ± 784 | 34,120 | 110.1 ± 2.9 |
| PRoPHET | 0.235 ± 0.005 | 24,710 ± 295 | 25,711 | 30.2 ± 0.7 |
| Spray-and-Wait | 0.353 ± 0.006 | 22,162 ± 308 | 14,354 | 10.6 ± 0.2 |

² Extra copies sent per delivered bundle.

Paired differences in delivery ratio (same seed, same workload): PRoPHET − Epidemic **+0.147 ± 0.005**, Spray − Epidemic **+0.266 ± 0.006**, PRoPHET − Spray **−0.118 ± 0.006**. All are significant, and the ordering held in 10 of 10 seeds. The pattern (flooding collapses under limited buffers, bounded replication wins) is the one reported in the DTN routing literature.

## Five traces, five different answers

The same experiment on all five datasets (delivery ratio, mean ± 95% CI; 10 paired seeds for the conference trace, 5 for the others; every run uses the whole trace except the office one, which is cut to its first 72 h of 274 h):

| Trace | Epidemic | PRoPHET | Spray-and-Wait | PRoPHET − Spray (paired) |
|---|---|---|---|---|
| Hypertext 2009 (conference) | 0.087 ± 0.003 | 0.235 ± 0.005 | **0.353 ± 0.006** | −0.118 ± 0.006 |
| Hospital ward | 0.053 ± 0.001 | 0.188 ± 0.007 | **0.195 ± 0.009** | −0.007 ± 0.006 |
| Office | 0.038 ± 0.003 | 0.033 ± 0.003 | **0.051 ± 0.005** | −0.018 ± 0.003 |
| Primary school | 0.158 ± 0.011 | **0.237 ± 0.011** | 0.222 ± 0.015 | +0.015 ± 0.008 |
| High school | 0.069 ± 0.003 | **0.201 ± 0.007** | 0.130 ± 0.008 | +0.070 ± 0.006 |

What this shows:

* **No router wins everywhere.** Spray-and-Wait is best on the conference, hospital and office traces; PRoPHET is best on both schools. A single trace would have crowned the wrong router in two of the five settings.
* **Statistical significance is not practical significance.** With paired seeds the confidence intervals are tight, so small gaps are detectable, but under about one percentage point they are negligible in practice. Treat the hospital trace (0.7 points) as a tie between PRoPHET and Spray-and-Wait; PRoPHET's lead at the primary school (1.5 points) is small.
* **Epidemic is never the best.** In the office trace it is almost level with PRoPHET (PRoPHET is even 0.005 lower).
* **Plausible reasons (hypotheses, not tested here):** in the schools the same people meet again and again within classes, which gives PRoPHET's contact history something to learn; at the conference mixing is more uniform and Spray's fast, bounded spreading wins; the office trace is sparse over many days and PRoPHET forwards very little (about 700 transfers per run against about 7,900 for Spray).

### Does PRoPHET's ageing change the ranking?

PRoPHET forgets: each ageing step (30 s by default) multiplies every predictability by 0.98, so on traces with long quiet periods such as nights the default wipes its history. The step is set with `--prophet-aging-interval`. Delivery ratio of PRoPHET with three steps against Spray-and-Wait (5 paired seeds, mean ± 95% CI):

| Trace | Spray-and-Wait | PRoPHET, 30 s (default) | PRoPHET, 600 s | PRoPHET, 3600 s |
|---|---|---|---|---|
| Primary school | 0.222 ± 0.015 | 0.237 ± 0.011 | 0.256 ± 0.011 | **0.259 ± 0.012** |
| High school | 0.130 ± 0.008 | **0.201 ± 0.007** | 0.154 ± 0.005 | 0.154 ± 0.005 |
| Hospital ward | **0.195 ± 0.009** | 0.188 ± 0.007 | 0.181 ± 0.008 | 0.189 ± 0.010 |

PRoPHET beats Spray-and-Wait on both schools with every ageing step, so that conclusion does not depend on the default; the hospital stays a tie. The best step differs by trace (longer at the primary school, the default at the high school), so the PRoPHET numbers elsewhere on this page are for the default and are not tuned.

Reproduce a row with, for example:

```bash
python run_simulation.py --contact-trace data/HighSchool2013_proximity_net.csv.gz \
    --duration 364000 --message-rate 1 --compare --runs 5
```

## What these results can and cannot tell you

* **Face-to-face proximity is not radio connectivity.** The sensors are RFID badges that detect people facing each other within about 1.5 m. That models *opportunistic networks carried by people*; it is **not** a measurement of radio coverage, so do not describe it as a real radio network.
* **20 s resolution.** Contacts shorter than one slot are invisible, and every recorded contact lasts at least 20 s (the median is exactly one slot). Bandwidth and bundle sizes in the simulator are therefore what decide whether a contact can carry anything.
* **Simulator parameters are defaults, not measurements.** Buffer size (80 bundles), TTL (a quarter of the run), link rate (100 kbit/s), the message rate and the random source/destination pairs are the disaster-scenario defaults. Rankings can change with them; in particular Epidemic's poor result is mostly **buffer congestion**, and larger buffers narrow the gap. Node attributes and CP-ABE policies are synthetic.
* **A fixed trace varies only the workload.** With one trace, `--runs` changes the seed, that is, which messages are generated and the keys, but the encounters are always the same. The confidence intervals therefore measure *workload* variability only. To say something about different mobility you need several traces, which is why the table above uses five.
* **Night and weekend gaps.** The populations are fixed and nobody wears a badge outside the study hours, so there are long empty periods; average latencies of several hours reflect that.
* **Licence.** Non-commercial; cite the papers and acknowledge SocioPatterns.
