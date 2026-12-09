# Verifier: use cases

1. **Clean listing.** IMEI valid, unique, no warning signs -> `verified`. The writer drafts a first message.
2. **No IMEI in the ad.** -> `guess`. The first message asks the seller for the IMEI and two photos; when they reply with it, the replies agent re-verifies.
3. **Typo'd IMEI.** One wrong digit fails the check-digit test -> `invalid`. Nothing is sent.
4. **Two sellers, one IMEI.** The second listing is `risky` ("IMEI also offered by …"): one of them is lying.
5. **Known bad actor.** `ph-block contact 0772000111`, and every current and future listing from that number is `invalid`.
6. **Seller you trust.** Closing deals raises a seller's trust score; a deal that falls through lowers it. Below the trust floor, a clean listing is held as `risky` for you to decide.
