-- 서비스 표(Django 모델)와 참조 표의 연결
ALTER TABLE projects ADD CONSTRAINT projects_country_fk FOREIGN KEY (target_country) REFERENCES country (country_code);
ALTER TABLE projects ADD CONSTRAINT projects_product_type_fk FOREIGN KEY (product_type) REFERENCES product_type (product_type_code);
ALTER TABLE project_versions ADD CONSTRAINT project_versions_country_fk FOREIGN KEY (target_country) REFERENCES country (country_code);
ALTER TABLE bench_items ADD CONSTRAINT bench_items_ingredient_fk FOREIGN KEY (ingredient_id) REFERENCES ingredient (ingredient_id);
ALTER TABLE manufacturer_matches ADD CONSTRAINT manufacturer_matches_maker_fk FOREIGN KEY (manufacturer_id) REFERENCES manufacturer (manufacturer_id);

-- 서비스(Django) 접속 권한: 서비스 표는 읽고 쓰고, 참조 표는 읽기만 한다.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fitch_service') THEN
    CREATE ROLE fitch_service NOLOGIN;
  END IF;
END $$;
GRANT fitch_reader TO fitch_service;
GRANT SELECT, INSERT, UPDATE, DELETE ON users, users_groups, users_user_permissions, projects, project_versions, bench_items, ai_runs, chat_messages, ai_usage, note_folders, lab_notes, lab_ab_tests, documents, saved_documents, manufacturer_matches, auth_group, auth_group_permissions, auth_permission, django_admin_log, django_content_type, django_session TO fitch_service;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO fitch_service;

-- 회원 정보가 Supabase의 anon, authenticated로 열리지 않게 한다.
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON users, users_groups, users_user_permissions, projects, project_versions, bench_items, ai_runs, chat_messages, ai_usage, note_folders, lab_notes, lab_ab_tests, documents, saved_documents, manufacturer_matches, auth_group, auth_group_permissions, auth_permission, django_admin_log, django_content_type, django_session, django_migrations FROM %I', r);
    END IF;
  END LOOP;
END $$;
