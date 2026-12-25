/* Synthetic delivery tickets for the review walkthrough. */
const exampleCSV = `date,account,text,label
2025-06-01,Aster,Delivery status unavailable,Tracking
2025-06-01,Aster,Check the temperature log for the vaccine shipment,Cold chain
2025-06-02,Lark,Delivery status unavailable,Tracking
2025-06-02,Lark,How long can my sample stay on ice?,Cold chain
2025-06-03,Cypress,Delivery status unavailable,Tracking
2025-06-03,Cypress,Keep these cartons refrigerated overnight,Cold chain
2025-06-04,Maple,Driver cannot access building,Access
2025-06-05,Maple,Try the side gate on 12th Street,Access
2025-06-05,Elm,Driver cannot access building,Access
2025-06-06,Elm,Could you confirm the pickup time?,Tracking
2025-06-07,Pine,Please call on arrival,Delivery
2025-06-07,Pine,Leave at reception,Delivery
2025-06-08,Pine,The driver left before we could sign,Delivery
2025-06-09,Briar,Where is the locker code?,Access
2025-06-10,Sumac,Notification settings changed,Account
2025-06-10,Hazel,Notification settings changed,Account
2025-06-11,Quartz,Notification settings changed,Account
2025-06-12,Violet,Notification settings changed,Account
2025-06-12,Aloe,Notification settings changed,Account
2025-06-13,Iris,Parcel returned to sender,Tracking
2025-06-14,Cedar,DELIVERY STATUS UNAVAILABLE,Tracking
2025-06-15,Juniper,Please update the delivery address,Delivery
2025-06-16,Cedar,Can I add a second temperature sensor?,Cold chain
2025-06-16,Birch,Driver cannot access building,Access
2025-06-17,Fern,Please call on arrival,Delivery
2025-06-18,Fern,Leave at reception,Delivery
2025-06-19,Briar,My locker code expired,Access
2025-06-20,Heather,Parcel returned to sender,Tracking
`;

if (typeof module !== 'undefined') module.exports = exampleCSV;
