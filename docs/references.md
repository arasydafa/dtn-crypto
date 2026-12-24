# References

Where the ideas, algorithms and data in this project come from. Every entry below was checked against its publisher or a bibliographic database; where a DOI could not be confirmed it is left out rather than guessed.

## Delay-tolerant networking

1. K. Fall, "A Delay-Tolerant Network Architecture for Challenged Internets," *Proc. ACM SIGCOMM 2003*, pp. 27–34.
2. V. Cerf, S. Burleigh, A. Hooke, L. Torgerson, R. Durst, K. Scott, K. Fall, H. Weiss, "Delay-Tolerant Networking Architecture," RFC 4838, April 2007. <https://www.rfc-editor.org/info/rfc4838>
3. S. Burleigh, K. Fall, E. Birrane III, "Bundle Protocol Version 7," RFC 9171, January 2022. <https://www.rfc-editor.org/info/rfc9171> (the PCAP export frames bundles after this specification; the simulator itself is not a conforming Bundle Protocol agent)
4. C. Bormann, P. Hoffman, "Concise Binary Object Representation (CBOR)," RFC 8949, December 2020. <https://www.rfc-editor.org/info/rfc8949> (bundle encoding)

## Routing algorithms

5. A. Vahdat, D. Becker, "Epidemic Routing for Partially-Connected Ad Hoc Networks," Duke University Technical Report CS-2000-06, 2000. (Epidemic)
6. A. Lindgren, A. Doria, O. Schelén, "Probabilistic routing in intermittently connected networks," *ACM SIGMOBILE Mobile Computing and Communications Review* 7(3):19–20, 2003. doi:[10.1145/961268.961272](https://doi.org/10.1145/961268.961272). (PRoPHET)
7. A. Lindgren, A. Doria, E. Davies, S. Grasic, "Probabilistic Routing Protocol for Intermittently Connected Networks," RFC 6693, August 2012. <https://www.rfc-editor.org/info/rfc6693> (PRoPHET specification)
8. T. Spyropoulos, K. Psounis, C. S. Raghavendra, "Spray and Wait: An Efficient Routing Scheme for Intermittently Connected Mobile Networks," *Proc. ACM SIGCOMM Workshop on Delay-Tolerant Networking (WDTN '05)*, 2005, pp. 252–259. (Spray-and-Wait)

## Cryptography

9. J. Bethencourt, A. Sahai, B. Waters, "Ciphertext-Policy Attribute-Based Encryption," *Proc. IEEE Symposium on Security and Privacy*, 2007, pp. 321–334. doi:[10.1109/SP.2007.11](https://doi.org/10.1109/SP.2007.11). (the CP-ABE scheme behind the `bsw07` backends)
10. P. S. L. M. Barreto, M. Naehrig, "Pairing-Friendly Elliptic Curves of Prime Order," *Selected Areas in Cryptography (SAC 2005)*, LNCS 3897, pp. 319–331. (the BN254 curve family)
11. R. Barbulescu, S. Duquesne, "Updating Key Size Estimations for Pairings," *Journal of Cryptology* 32(4):1298–1336, 2019. doi:[10.1007/s00145-018-9280-5](https://doi.org/10.1007/s00145-018-9280-5). (why BN254 is treated as about 100-bit and BLS12-381 as the default)
12. A. Faz-Hernandez, S. Scott, N. Sullivan, R. S. Wahby, C. A. Wood, "Hashing to Elliptic Curves," RFC 9380, August 2023. doi:[10.17487/RFC9380](https://doi.org/10.17487/RFC9380). (the standard way to hash to a curve; see the note below)
13. K. Moriarty, B. Kaliski, J. Jonsson, A. Rusch, "PKCS #1: RSA Cryptography Specifications Version 2.2," RFC 8017, November 2016. <https://www.rfc-editor.org/info/rfc8017> (RSA-OAEP and RSA-PSS)
14. M. Dworkin, "Recommendation for Block Cipher Modes of Operation: Galois/Counter Mode (GCM) and GMAC," NIST SP 800-38D, 2007. (AES-GCM)
15. H. Krawczyk, P. Eronen, "HMAC-based Extract-and-Expand Key Derivation Function (HKDF)," RFC 5869, May 2010. <https://www.rfc-editor.org/info/rfc5869>

### Where this project differs from the cited work

* Hashing attributes to the curve uses try-and-increment (with cofactor clearing on BLS12-381), **not** the RFC 9380 construction.
* BSW07 is adapted to an asymmetric (type-3) pairing, whereas the original paper describes a symmetric one.
* Only chosen-plaintext security is claimed; attribute revocation and multiple authorities are not supported. The implementation is pure Python and not constant-time. See [CP-ABE Access Control](crypto/cp-abe.md).

## Related work: attribute-based encryption in delay-tolerant networks

16. A. Sudarsono, T. Nakanishi, "A Secure Data Exchange System in Wireless Delay Tolerant Network Using Attribute-Based Encryption," *Journal of Information Processing* 25:234–243, 2017. <https://www.jstage.jst.go.jp/article/ipsjjip/25/0/25_234/_article> (applies ABE to content access and to the authentication of routing messages in wireless DTNs; closely related prior work from the same research area as this project)
17. A. Sudarsono, T. Nakanishi, "An Implementation of Secure Data Exchange in Wireless Delay Tolerant Network Using Attribute-Based Encryption," *Proc. Second International Symposium on Computing and Networking (CANDAR 2014)*, pp. 536–542. doi:[10.1109/CANDAR.2014.34](https://doi.org/10.1109/CANDAR.2014.34). (conference version of the work above)
18. S. Huda, A. Sudarsono, T. Harsono, "Secure Communication and Information Exchange using Authenticated Ciphertext Policy Attribute-Based Encryption in Mobile Ad-hoc Network," *EMITTER International Journal of Engineering Technology* 4(1), 2016. doi:[10.24003/emitter.v4i1.116](https://doi.org/10.24003/emitter.v4i1.116). (CP-ABE combined with AES and HMAC in a mobile ad-hoc network)
19. Munsyi, A. Sudarsono, M. U. H. Al Rasyid, "Secure Data Sensor in Environmental Monitoring System Using Attribute-Based Encryption with Revocation," *International Journal on Advanced Science, Engineering and Information Technology* 7(2), 2017. (CP-ABE with user revocation, which this project does not support)

## Simulation and data

20. A. Keränen, J. Ott, T. Kärkkäinen, "The ONE Simulator for DTN Protocol Evaluation," *Proc. SIMUTools 2009*. doi:[10.4108/ICST.SIMUTOOLS2009.5674](https://doi.org/10.4108/ICST.SIMUTOOLS2009.5674). (the contact-trace format named `one` follows its connection events; this project is a separate implementation)

### Contact traces

The five real datasets are third-party data from the [SocioPatterns](https://www.sociopatterns.org) collaboration, released under Creative Commons licences that require attribution and allow non-commercial use only. They are not part of this repository (see [Real Contact Traces](simulator/real-traces.md)). If you publish results obtained with them, cite the papers below and acknowledge the SocioPatterns collaboration.

| Dataset | Cite |
|---|---|
| ACM Hypertext 2009 conference | L. Isella, J. Stehlé, A. Barrat, C. Cattuto, J.-F. Pinton, W. Van den Broeck, "What's in a crowd? Analysis of face-to-face behavioral networks," *Journal of Theoretical Biology* 271(1):166–180, 2011. doi:[10.1016/j.jtbi.2010.11.033](https://doi.org/10.1016/j.jtbi.2010.11.033) |
| Hospital ward, Lyon | P. Vanhems et al., "Estimating Potential Infection Transmission Routes in Hospital Wards Using Wearable Proximity Sensors," *PLoS ONE* 8(9):e73970, 2013. |
| Office building | M. Génois et al., "Data on face-to-face contacts in an office building suggest a low-cost vaccination strategy based on community linkers," *Network Science* 3:326, 2015. |
| Primary school | V. Gemmetto, A. Barrat, C. Cattuto, "Mitigation of infectious disease at school: targeted class closure vs school closure," *BMC Infectious Diseases* 14:695, 2014; J. Stehlé et al., "High-Resolution Measurements of Face-to-Face Contact Patterns in a Primary School," *PLoS ONE* 6(8):e23176, 2011. |
| High school, Marseilles | R. Mastrandrea, J. Fournet, A. Barrat, "Contact patterns in a high school: a comparison between data collected using wearable sensors, contact diaries and friendship surveys," *PLoS ONE* 10(9):e0136497, 2015. |
