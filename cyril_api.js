/**
 * @NApiVersion 2.x
 * @NScriptType restlet
 * @NModuleScope SameAccount
 */
define(['N/https', 'N/record', 'N/log'], function (https, record, log) {

    /*------------------------------------------------------------------
      EDIT THESE CONSTANTS ONLY
    ------------------------------------------------------------------*/
    var OUT_URL        = 'https://79ef3c7372a8.ngrok-free.app/netsuite/order';

    var WEIGHT_FIELD   = 'custbody_total_weight'; // '' → sum line weights
    var PRIORITY_FIELD = 'custbody_priority';     // '' → default 'normal'
    var POSTCODE_FIELD = '';                      // '' → scrape from address
    /*------------------------------------------------------------------*/

    /** Build JSON payload expected by FastAPI */
    function buildPayload(so) {
        // ---------- weight ----------
        var weight = 0;
        if (WEIGHT_FIELD && so.getValue({ fieldId: WEIGHT_FIELD })) {
            weight = parseFloat(so.getValue({ fieldId: WEIGHT_FIELD })) || 0;
        } else {
            var lines = so.getLineCount({ sublistId: 'item' });
            for (var i = 0; i < lines; i++) {
                var qty = parseFloat(so.getSublistValue({
                    sublistId: 'item', fieldId: 'quantity', line: i
                })) || 0;
                var wgt = parseFloat(so.getSublistValue({
                    sublistId: 'item', fieldId: 'weight', line: i
                })) || 0;
                weight += qty * wgt;
            }
        }

        // ---------- postcode ----------
        var postcode = '';
        if (POSTCODE_FIELD && so.getValue({ fieldId: POSTCODE_FIELD })) {
            postcode = String(so.getValue({ fieldId: POSTCODE_FIELD }));
        } else {
            var addr = so.getValue({ fieldId: 'shipaddr' }) || '';
            var m = addr.match(/[A-Z0-9 ]+$/i);
            postcode = m ? m[0].trim() : '';
        }

        // ---------- priority ----------
        var priority = 'normal';
        if (PRIORITY_FIELD && so.getValue({ fieldId: PRIORITY_FIELD })) {
            priority = String(so.getValue({ fieldId: PRIORITY_FIELD })).toLowerCase();
        }

        return {
            id       : so.getValue({ fieldId: 'tranid' }),
            customer : so.getText({ fieldId: 'entity' }),
            postcode : postcode,
            weight   : weight,
            ship_date: so.getValue({ fieldId: 'shipdate' }),
            priority : priority
        };
    }

    /** POST handler */
    function post(context) {
        try {
            if (!context.internalId) {
                return { error: 'POST body must include {"internalId": 123}' };
            }

            var so = record.load({
                type: record.Type.SALES_ORDER,
                id  : context.internalId
            });

            var payload  = buildPayload(so);
            log.debug({ title: 'Wave payload', details: payload });

            var resp = https.post({
                url    : OUT_URL,
                headers: { 'Content-Type': 'application/json' },
                body   : JSON.stringify(payload)
            });

            return {
                forwardStatus: resp.code,
                bodySent     : payload,
                fastApiReply : resp.body
            };

        } catch (e) {
            log.error({ title: 'RESTlet error', details: e });
            return { error: e.message };
        }
    }

    /* Expose HTTP verbs */
    return { post: post };
});
