-- A neutralized copy (e.g. an odoo.sh staging build of production) must not call
-- the AI providers with the production keys nor spend their credit.
UPDATE res_company
   SET ai_import_anthropic_key = NULL,
       ai_import_openai_key = NULL,
       ai_import_gemini_key = NULL;

UPDATE account_ai_import_batch
   SET state = 'paused'
 WHERE state IN ('queued', 'processing');
