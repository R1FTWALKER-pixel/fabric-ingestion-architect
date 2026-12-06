# SAP connector capabilities for Fabric Copy Data activity

The Bronze ingestion mechanism is the native Fabric pipeline Copy Data activity. The user creates/selects a secure Fabric Connection; this is not a separate custom connector. Validate source route support and network prerequisites below.

# SAP connector capability notes

Last reviewed: 2026-12-06. Re-check current Microsoft documentation and the tenant UI before deployment.

| Fabric connector route | Pipeline Copy source | Guidance |
|---|---:|---|
| SAP HANA database | Yes | On-premises gateway; SAP HANA ODBC client on gateway machine |
| SAP Table Application Server | Yes | On-premises gateway; check exact connector setup |
| SAP BW Application Server | No in current connector matrix | Use Dataflow Gen2 route if suitable |
| SAP BW Message Server | No in current connector matrix | Use Dataflow Gen2 route if suitable |
| SAP BW Open Hub Application Server | Yes | Separate Open Hub route; validate version/prerequisites |
| SAP BW Open Hub Message Server | Yes | Separate Open Hub route; validate version/prerequisites |

Sources:
- HANA overview: https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-hana-overview
- HANA copy activity: https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-hana-copy-activity
- SAP Table Application Server: https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-table-application-server-overview
- SAP BW Application Server: https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-bw-application-server-overview
- SAP BW Open Hub Message Server: https://learn.microsoft.com/en-us/fabric/data-factory/connector-sap-bw-open-hub-message-server-overview
- Connector matrix: https://learn.microsoft.com/en-us/fabric/data-factory/connector-overview

HANA Copy requires an on-premises gateway and HANA ODBC driver installed on the gateway machine. HANA source configuration supports table or query mode. Do not invent connection GUIDs.

SAP BW Application Server and SAP BW Open Hub are not interchangeable. The former is currently listed for Dataflow Gen2, while Open Hub has Pipeline Copy capabilities. If the requested BW object is not exposed through Open Hub or another supported route, explain the limitation and offer a Dataflow Gen2 path where appropriate.

"Independent" and "dependent" describe this ingestion graph, not official SAP table categories. Do not classify using names alone. Use SAP metadata, relationship documentation, and data-owner confirmation.
