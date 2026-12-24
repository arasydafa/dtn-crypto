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
| Epidemic | 0.055 ± 0.002 | 26,817 ± 1,357 | 34,029 | 175.3 ± 7.1 |
| PRoPHET | 0.143 ± 0.006 | 24,610 ± 387 | 25,834 | 50.7 ± 2.6 |
| Spray-and-Wait | 0.227 ± 0.009 | 22,099 ± 342 | 14,470 | 17.2 ± 0.7 |

² Extra copies sent per delivered bundle.

Paired differences in delivery ratio (same seed, same workload): PRoPHET − Epidemic **+0.088 ± 0.005**, Spray − Epidemic **+0.172 ± 0.008**, PRoPHET − Spray **−0.084 ± 0.004**. All are significant, and the ordering held in 10 of 10 seeds. The pattern (flooding collapses under limited buffers, bounded replication wins) is the one reported in the DTN routing literature.

MULTI_TRACE_PLACEHOLDER

## What these results can and cannot tell you

* **Face-to-face proximity is not radio connectivity.** The sensors are RFID badges that detect people facing each other within about 1.5 m. That models *opportunistic networks carried by people*; it is **not** a measurement of radio coverage, so do not describe it as a real radio network.
* **20 s resolution.** Contacts shorter than one slot are invisible, and every recorded contact lasts at least 20 s (the median is exactly one slot). Bandwidth and bundle sizes in the simulator are therefore what decide whether a contact can carry anything.
* **Simulator parameters are defaults, not measurements.** Buffer size (80 bundles), TTL (a quarter of the run), link rate (100 kbit/s), the message rate and the random source/destination pairs are the disaster-scenario defaults. Rankings can change with them; in particular Epidemic's poor result is mostly **buffer congestion**, and larger buffers narrow the gap. Node attributes and CP-ABE policies are synthetic.
* **A fixed trace varies only the workload.** With one trace, `--runs` changes the seed, that is, which messages are generated and the keys, but the encounters are always the same. The confidence intervals therefore measure *workload* variability only. To say something about different mobility you need several traces, which is why the table above uses five.
* **Night and weekend gaps.** The populations are fixed and nobody wears a badge outside the study hours, so there are long empty periods; average latencies of several hours reflect that.
* **Licence.** Non-commercial; cite the papers and acknowledge SocioPatterns.
