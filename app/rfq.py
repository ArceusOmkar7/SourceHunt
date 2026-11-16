from .models import OrderRequest


def draft_rfq(order: OrderRequest, supplier: dict) -> str:
    """Fixed template: an RFQ goes to a real company, so the wording is not left to the LLM."""
    needs = [order.product]
    if order.material:
        needs.append(f"material/grade: {order.material}")
    if order.quantity_per_month:
        needs.append(f"quantity: {order.quantity_per_month} per month")
    certs = [c["standard"] for c in supplier["certifications"]]
    cert_line = f"We understand you hold: {', '.join(certs)}. " if certs else ""
    return (
        f"Subject: Request for quotation - {order.product}\n\n"
        f"Dear {supplier['name']} team,\n\n"
        f"We are looking for a supplier for: {'; '.join(needs)}.\n"
        f"{cert_line}Please share:\n"
        "1. Monthly production capacity for this product and the size/grade range you can supply\n"
        "2. Lead time for a first order and for repeat orders\n"
        "3. Minimum order quantity and your price per unit/tonne, with payment terms\n"
        "4. Copies of your current test certificates, and for each ISO / BIS certificate its number, the issuing\n"
        "   body, and any verification link or QR code printed on it\n"
        "5. If your company is listed on IAF CertSearch (iafcertsearch.org), the public profile link for your\n"
        "   company. Your certification body can give you the activation code if you have not activated it\n\n"
        "Regards"
    )
